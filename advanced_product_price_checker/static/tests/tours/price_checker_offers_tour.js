/** @odoo-module **/
/**
 * Offers tour (see tests/test_offers.py for the data): the offers of the
 * selected variant follow the variant matrix.
 */
import { registry } from "@web/core/registry";

registry.category("web_tour.tours").add("advanced_product_price_checker_offers_tour", {
    steps: () => [
        {
            content: "The kiosk is mounted",
            trigger: ".o_ppc_root.o_ppc_ready .o_ppc_idle",
        },
        {
            content: "Scan the Red / M barcode",
            trigger: ".o_ppc_search_input",
            run: "edit PPCREDM0001",
        },
        {
            content: "Submit",
            trigger: ".o_ppc_search_btn",
            run: "click",
        },
        {
            content: "Buy X get Y offer of the red variants",
            trigger: ".o_ppc_offer[data-program-type='buy_x_get_y'] .o_ppc_offer_condition:contains('Buy 2')",
        },
        {
            content: "The free product is named",
            trigger: ".o_ppc_offer[data-program-type='buy_x_get_y'] .o_ppc_offer_reward:contains('PPC Gift Mug')",
        },
        {
            content: "The discount code is displayed",
            trigger: ".o_ppc_offer_code code:contains('PPCWELCOME')",
        },
        {
            content: "The dated promotion shows its end date",
            trigger: ".o_ppc_offer[data-program-type='promotion'] .o_ppc_offer_until",
        },
        {
            content: "Switch to Blue",
            trigger: ".o_ppc_value[data-value-name='Blue']",
            run: "click",
        },
        {
            content: "Blue / S is selected",
            trigger: ".o_ppc_default_code:contains('PPC-BLU-S')",
        },
        {
            content: "The red-only offer is gone",
            trigger: ".o_ppc_offers:not(:has(.o_ppc_offer[data-program-type='buy_x_get_y']))",
        },
        {
            content: "The other offers remain",
            trigger: ".o_ppc_offer[data-program-type='promotion']",
        },
    ],
});
