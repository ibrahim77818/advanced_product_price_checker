# -*- coding: utf-8 -*-
# Part of advanced_product_price_checker. License LGPL-3.0 (https://www.gnu.org/licenses/lgpl-3.0.html).
"""Promotions & Loyalty offers. Skipped when the ``loyalty`` app is not installed."""
from datetime import timedelta
from unittest import SkipTest

from odoo import Command, fields
from odoo.tests import HttpCase, TransactionCase, tagged

from .common import PriceCheckerCommon


class OffersCommon(PriceCheckerCommon):

    @classmethod
    def setup_offers(cls):
        if 'loyalty.program' not in cls.env:
            raise SkipTest('Promotions & Loyalty (loyalty) is not installed')
        cls.setup_price_checker_data()
        env = cls.env
        # Other programs of the database (demo data) must not interfere.
        env['loyalty.program'].search([]).write({'active': False})
        cls.red_variants = cls.red_s | cls.red_m
        cls.gift = env['product.product'].create({'name': 'PPC Gift Mug', 'sale_ok': True})
        Program = env['loyalty.program']
        cls.bxgy = Program.create({
            'name': 'PPC Red bundle',
            'program_type': 'buy_x_get_y',
            'rule_ids': [Command.create({
                'product_ids': [Command.set(cls.red_variants.ids)],
                'reward_point_mode': 'unit', 'reward_point_amount': 1, 'minimum_qty': 1,
            })],
            'reward_ids': [Command.create({
                'reward_type': 'product', 'reward_product_id': cls.gift.id,
                'reward_product_qty': 1, 'required_points': 2,
            })],
        })
        cls.tee_promo = Program.create({
            'name': 'PPC Tee week',
            'program_type': 'promotion',
            'date_to': fields.Date.today() + timedelta(days=10),
            'rule_ids': [Command.create({
                'product_ids': [Command.set(cls.template.product_variant_ids.ids)],
                'reward_point_mode': 'order', 'minimum_qty': 1,
            })],
            'reward_ids': [Command.create({
                'reward_type': 'discount', 'discount': 15, 'discount_mode': 'percent',
                'discount_applicability': 'specific',
                'discount_product_ids': [Command.set(cls.template.product_variant_ids.ids)],
            })],
        })
        cls.code_promo = Program.create({
            'name': 'PPC Welcome',
            'program_type': 'promo_code',
            'rule_ids': [Command.create({
                'mode': 'with_code', 'code': 'PPCWELCOME', 'reward_point_mode': 'order',
                'minimum_amount': 100,
            })],
            'reward_ids': [Command.create({
                'reward_type': 'discount', 'discount': 10, 'discount_mode': 'percent',
                'discount_applicability': 'order',
            })],
        })

    def _offers_of(self, product, config=None):
        kiosk = (config or self.config)._ppc_kiosk_env('en_US')
        payload = kiosk._ppc_product_payload(product)
        variant = next(v for v in payload['variants'] if v['id'] == product.id)
        return {o['id']: o for o in payload['offers'] if o['id'] in variant['offer_ids']}


@tagged('post_install', '-at_install', 'advanced_product_price_checker')
class TestPriceCheckerOffers(OffersCommon, TransactionCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.setup_offers()

    def test_buy_x_get_y_only_on_rule_products(self):
        offers = self._offers_of(self.red_m)
        self.assertIn(self.bxgy.id, offers)
        offer = offers[self.bxgy.id]
        self.assertEqual(offer['name'], 'PPC Red bundle')
        self.assertEqual(offer['type'], 'buy_x_get_y')
        self.assertEqual(offer['condition'], 'Buy 2', "2 points needed, 1 point per unit")
        self.assertEqual(offer['rewards'], ['Get PPC Gift Mug free'])
        self.assertNotIn(self.bxgy.id, self._offers_of(self.blue_s),
                         "Blue is not part of the rule: no offer")

    def test_reward_product_carries_the_offer(self):
        offers = self._offers_of(self.gift)
        self.assertIn(self.bxgy.id, offers, "The free product shows the offer that gives it away")

    def test_specific_discount_names_the_product_and_end_date(self):
        offer = self._offers_of(self.blue_s)[self.tee_promo.id]
        self.assertEqual(offer['rewards'], ['15% off PPC Test Tee'],
                         "All variants of one template: the template name is used")
        self.assertTrue(offer['valid_until'])
        self.assertEqual(offer['condition'], '')

    def test_discount_code_and_option(self):
        offer = self._offers_of(self.red_s)[self.code_promo.id]
        self.assertEqual(offer['code'], 'PPCWELCOME')
        self.assertTrue(offer['condition'].startswith('Spend '))
        self.assertEqual(offer['rewards'], ['10% off your order'])
        self.config.offers_with_code = False
        self.assertNotIn(self.code_promo.id, self._offers_of(self.red_s),
                         "Offers needing a code are hidden when codes are excluded")

    def test_order_wide_option(self):
        self.code_promo.rule_ids.write({'mode': 'auto'})
        self.code_promo.trigger = 'auto'
        self.assertIn(self.code_promo.id, self._offers_of(self.blue_s),
                      "A program without product filter applies to every product")
        self.config.offers_order_wide = False
        self.assertNotIn(self.code_promo.id, self._offers_of(self.blue_s))

    def test_expired_archived_other_company_excluded(self):
        self.tee_promo.date_to = fields.Date.today() - timedelta(days=1)
        self.assertNotIn(self.tee_promo.id, self._offers_of(self.red_m), "Expired")
        self.bxgy.active = False
        self.assertNotIn(self.bxgy.id, self._offers_of(self.red_m), "Archived")
        other_company = self.env['res.company'].create({'name': 'PPC Other Co'})
        self.code_promo.company_id = other_company
        self.assertNotIn(self.code_promo.id, self._offers_of(self.red_m), "Other company")

    def test_coupon_and_loyalty_cards_are_not_offers(self):
        self.bxgy.program_type = 'loyalty'
        self.assertNotIn(self.bxgy.id, self._offers_of(self.red_m))

    def test_offers_disabled(self):
        self.config.show_offers = False
        payload = self.config._ppc_kiosk_env('en_US')._ppc_product_payload(self.red_m)
        self.assertEqual(payload['offers'], [])
        self.assertTrue(all(not v['offer_ids'] for v in payload['variants']))

    def test_start_date_and_pricelist_restriction(self):
        """Odoo 17+: programs can start later and be limited to some pricelists."""
        self.bxgy.date_from = fields.Date.today() + timedelta(days=1)
        self.assertNotIn(self.bxgy.id, self._offers_of(self.red_m), "Not started yet")
        self.bxgy.date_from = False
        other_pricelist = self.env['product.pricelist'].create({'name': 'PPC Wholesale'})
        self.bxgy.pricelist_ids = other_pricelist
        self.assertNotIn(self.bxgy.id, self._offers_of(self.red_m),
                         "Limited to a pricelist the kiosk does not display")
        self.bxgy.pricelist_ids = self.pricelist_members
        self.assertIn(self.bxgy.id, self._offers_of(self.red_m))


@tagged('post_install', '-at_install', 'advanced_product_price_checker')
class TestPriceCheckerOffersUi(OffersCommon, HttpCase):

    @classmethod
    def setUpClass(cls):
        super().setUpClass()
        cls.setup_offers()
        cls.config.write({'clear_delay': 0, 'camera_enabled': False})

    def test_offers_tour(self):
        self.start_tour('/product_checker/token/%s' % self.config.token,
                        'advanced_product_price_checker_offers_tour')
