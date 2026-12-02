"""Run the reviewed Python suite against committed configuration bytes."""

from hashlib import sha256
from pathlib import Path
from unittest import FunctionTestCase, TestResult, TestSuite

from . import synthetic_service
from .model import CHECKS


# SHA-256 of fixtures/proofrelay/manifest.json.
APPROVED_MANIFEST = '5282c984155b2fa13c16e69156e2306b68f31f8e12ba75bf76737b92971b77f7'


def checkout_test(config):
    if not synthetic_service.checkout_routes(config):
        raise AssertionError('Checkout must accept a primary or canary route.')


def webhook_test(config):
    if not synthetic_service.webhook_routes(config):
        raise AssertionError('Webhook requires the primary route.')


def pricing_test(catalog):
    if synthetic_service.pricing_tiers(catalog) != ['free', 'pro']:
        raise AssertionError('Pricing must preserve the free and pro tiers.')


TESTS = {
    'checkout-route-test': checkout_test,
    'webhook-route-test': webhook_test,
    'pricing-tier-test': pricing_test,
}


def run_verified_suite(files, selected=None):
    checks = TESTS if selected is None else selected
    test_digest = sha256(Path(__file__).read_bytes()).hexdigest()
    service_digest = sha256(Path(synthetic_service.__file__).read_bytes()).hexdigest()
    results = {}
    for check in checks:
        artifact, _ = CHECKS[check]
        content = files[artifact]
        test = TESTS[check]
        suite = TestSuite([FunctionTestCase(lambda: test(content))])
        result = TestResult()
        suite.run(result)
        if result.errors:
            _, traceback = result.errors[0]
            detail = traceback.strip().splitlines()[-1]
            raise ValueError(f'Invalid input {artifact!r} for check {check!r}: {detail}')
        results[check] = {
            'result': 'pass' if result.wasSuccessful() else 'fail',
            'input_sha256': sha256(content).hexdigest(),
            'test_sha256': test_digest,
            'service_sha256': service_digest,
        }
    return results
