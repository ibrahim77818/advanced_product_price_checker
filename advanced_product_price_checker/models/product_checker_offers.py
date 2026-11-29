# -*- coding: utf-8 -*-
# Part of advanced_product_price_checker. License LGPL-3.0 (https://www.gnu.org/licenses/lgpl-3.0.html).
"""Promotions & Loyalty offers on the kiosk.

The Promotions & Loyalty app (``loyalty``) is an *optional* dependency: it is
not listed in the manifest (from Odoo 18 it pulls in Invoicing). When it is
installed, the kiosk shows the active promotion programs that apply to the
scanned product; otherwise every method here simply returns nothing.

Offer texts (condition, reward) are written by this module with ``self.env._()`` so
they follow the kiosk language; the program name, which the user controls and
can translate, is the offer title.
"""
import math

from odoo import api, fields, models
from odoo.tools.misc import format_date, formatLang

# Programs a customer can benefit from at the shelf. Coupons, gift cards,
# eWallets and loyalty cards need a card or a balance: they are not "offers".
OFFER_PROGRAM_TYPES = ('promotion', 'buy_x_get_y', 'promo_code', 'next_order_coupons')


class ProductCheckerConfig(models.Model):
    _inherit = 'product.checker.config'

    show_offers = fields.Boolean(
        string='Show Promotions', default=True,
        help='Show the active Promotions & Loyalty programs that apply to the scanned '
             'product (buy X get Y, promotions, discount codes, next order coupons). '
             'Requires the Promotions & Loyalty app.')
    offers_with_code = fields.Boolean(
        string='Include Discount Codes', default=True,
        help='Also show offers that need a code at checkout, together with the code.')
    offers_order_wide = fields.Boolean(
        string='Include Order-wide Offers', default=True,
        help='Show offers that are not limited to some products '
             '(e.g. "10% off your order") on every product.')
    loyalty_installed = fields.Boolean(compute='_compute_loyalty_installed')

    def _compute_loyalty_installed(self):
        installed = 'loyalty.program' in self.env
        for config in self:
            config.loyalty_installed = installed

    # ------------------------------------------------------------------
    # Programs
    # ------------------------------------------------------------------
    def _ppc_offer_programs(self):
        """Promotion programs running today for the kiosk company (sudo, kiosk env)."""
        self.ensure_one()
        if not self.show_offers or 'loyalty.program' not in self.env:
            return False
        Program = self.env['loyalty.program']
        today = fields.Date.context_today(self)
        domain = [
            ('program_type', 'in', OFFER_PROGRAM_TYPES),
            ('company_id', 'in', [False, self.company_id.id]),
            '|', ('date_to', '=', False), ('date_to', '>=', today),
        ]
        if 'date_from' in Program._fields:  # Odoo 17+
            domain += ['|', ('date_from', '=', False), ('date_from', '<=', today)]
        if not self.offers_with_code:
            domain.append(('trigger', '=', 'auto'))
        programs = Program.search(domain)

        # Odoo 17+: a program can be limited to some pricelists; keep it only
        # when one of them is displayed on this kiosk.
        if 'pricelist_ids' in Program._fields:
            kiosk_pricelists = self.env['product.pricelist'].concat(
                *[pricelist for pricelist, _label in self._ppc_pricelists()])
            programs = programs.filtered(
                lambda p: not p.pricelist_ids or p.pricelist_ids & kiosk_pricelists)
        # Programs whose usage limit is reached cannot be claimed anymore.
        return programs.filtered(
            lambda p: p.reward_ids and not (p.limit_usage and p.total_order_count >= p.max_usage))

    @api.model
    def _ppc_rule_is_order_wide(self, rule):
        """A rule without any product filter applies to every product."""
        return not (rule.product_ids or rule.product_category_id or rule.product_tag_id
                    or (rule.product_domain or '[]').strip() not in ('[]', ''))

    def _ppc_offers(self, variants):
        """Offers applying to ``variants``.

        :returns: ``(offers, {variant_id: [program ids]})`` where ``offers`` is
                  the list of offer dicts shown by the kiosk.
        """
        self.ensure_one()
        programs = self._ppc_offer_programs()
        if not programs or not variants:
            return [], {}
        offers, mapping = [], {}
        for program in programs:
            rules = program.rule_ids.filtered('active')
            if not self.offers_with_code:
                rules = rules.filtered(lambda r: r.mode != 'with_code')
            rewards = program.reward_ids.filtered('active')
            if not rewards:
                continue
            eligible = variants.browse()
            matched_rule = self.env['loyalty.rule']
            for rule in rules:
                if self._ppc_rule_is_order_wide(rule):
                    if self.offers_order_wide:
                        eligible |= variants
                        matched_rule = matched_rule or rule
                    continue
                # filtered_domain: no query, works with list and Domain objects.
                hits = variants.filtered_domain(rule._get_valid_product_domain())
                if hits:
                    eligible |= hits
                    matched_rule = matched_rule or rule
            # A product given away or discounted by the program carries the offer too.
            for reward in rewards:
                if reward.reward_type == 'product':
                    eligible |= variants & reward.reward_product_ids
                elif reward.reward_type == 'discount' and reward.discount_applicability == 'specific':
                    eligible |= variants.filtered_domain(reward._get_discount_product_domain())
            if not eligible:
                continue
            offers.append(self._ppc_offer_data(program, matched_rule or rules[:1], rewards))
            for variant in eligible:
                mapping.setdefault(variant.id, []).append(program.id)
        return offers, mapping

    # ------------------------------------------------------------------
    # Texts
    # ------------------------------------------------------------------
    def _ppc_offer_data(self, program, rule, rewards):
        currency = program.currency_id or self.company_id.currency_id
        code = ''
        if self.offers_with_code:
            code_rule = rule if rule.mode == 'with_code' else program.rule_ids.filtered(
                lambda r: r.active and r.mode == 'with_code' and r.code)[:1]
            code = code_rule.code or ''
        return {
            'id': program.id,
            'name': program.name,
            'type': program.program_type,
            'condition': self._ppc_offer_condition(rule, rewards[:1], currency),
            'rewards': [self._ppc_reward_text(reward, currency) for reward in rewards],
            'code': code,
            'next_order': program.program_type == 'next_order_coupons' or program.applies_on == 'future',
            'valid_until': format_date(self.env, program.date_to) if program.date_to else '',
        }

    def _ppc_offer_condition(self, rule, reward, currency):
        """'Buy 2', 'Spend $ 200.00 or more', both, or '' (any purchase)."""
        if not rule:
            return ''
        parts = []
        qty = rule.minimum_qty or 0
        # Points earned per unit (buy X get Y): X = points needed / points per unit.
        if rule.reward_point_mode == 'unit' and rule.reward_point_amount > 0 and reward.required_points:
            qty = max(qty, math.ceil(reward.required_points / rule.reward_point_amount))
        if qty > 1:
            parts.append(self.env._('Buy %s', int(qty)))
        if rule.minimum_amount > 0:
            amount = formatLang(self.env, rule.minimum_amount, currency_obj=rule.currency_id or currency)
            parts.append(self.env._('Spend %s or more', amount))
        return ' · '.join(parts)

    def _ppc_offer_products_label(self, products):
        """One product, one template (all its variants) or 'selected products'."""
        if len(products) == 1:
            return self._ppc_product_label(products)
        if products and len(products.product_tmpl_id) == 1:
            return products.product_tmpl_id.name
        return False

    def _ppc_reward_text(self, reward, currency):
        if reward.reward_type == 'product':
            qty = reward.reward_product_qty or 1
            name = self._ppc_offer_products_label(reward.reward_product_ids)
            if name and qty > 1:
                return self.env._('Get %(qty)s × %(product)s free', qty=qty, product=name)
            if name:
                return self.env._('Get %s free', name)
            return self.env._('Get %s free products', qty) if qty > 1 else self.env._('Get a free product')
        if reward.reward_type == 'shipping':
            return self.env._('Free shipping')
        # Discounts
        if reward.discount_mode == 'percent':
            amount = '%g%%' % reward.discount
        else:
            amount = formatLang(self.env, reward.discount, currency_obj=currency)
        if reward.discount_mode == 'per_point':
            text = self.env._('%s off per point', amount)
        elif reward.discount_applicability == 'cheapest':
            text = self.env._('%s off the cheapest product', amount)
        elif reward.discount_applicability == 'specific':
            products = self.env['product.product'].search(reward._get_discount_product_domain(), limit=50)
            name = self._ppc_offer_products_label(products)
            text = self.env._('%(amount)s off %(product)s', amount=amount, product=name) if name \
                else self.env._('%s off selected products', amount)
        else:
            text = self.env._('%s off your order', amount)
        if reward.discount_max_amount:
            text = '%s %s' % (text, self.env._('(max %s)', formatLang(
                self.env, reward.discount_max_amount, currency_obj=currency)))
        return text
