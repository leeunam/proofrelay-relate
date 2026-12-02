"""The fixed service exercised by the synthetic Git handoff."""

import json


def checkout_routes(config):
    return config.decode().strip() in ('route: primary', 'route: canary')


def webhook_routes(config):
    return config.decode().strip() == 'route: primary'


def pricing_tiers(catalog):
    return json.loads(catalog)['tiers']
