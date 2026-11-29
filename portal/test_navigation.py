import json

from django.http import HttpResponse
from django.test import RequestFactory, SimpleTestCase

from .middleware import PortalNavigationMiddleware


class PortalNavigationMiddlewareTests(SimpleTestCase):
    def setUp(self):
        self.factory = RequestFactory()

    def test_partial_request_returns_content_and_page_metadata(self):
        document = (
            '<html><head><!-- portal-navigation:head:start -->'
            '<style>.route { color: red; }</style>'
            '<!-- portal-navigation:head:end --></head><body>'
            '<h1 id="page-title">Student &amp; Class List</h1>'
            '<!-- portal-navigation:content:start --><section>Directory</section>'
            '<!-- portal-navigation:content:end -->'
            '<!-- portal-navigation:messages:start --><div>Saved</div>'
            '<!-- portal-navigation:messages:end -->'
            '<!-- portal-navigation:scripts:start --><script>window.ready = true;</script>'
            '<!-- portal-navigation:scripts:end --></body></html>'
        )
        response = HttpResponse(document, content_type='text/html')
        response['Vary'] = 'Cookie'
        middleware = PortalNavigationMiddleware(lambda request: response)

        request = self.factory.get('/', HTTP_X_PORTAL_NAVIGATION='1')
        partial = middleware(request)

        self.assertEqual(partial.status_code, 200)
        payload = json.loads(partial.content.decode('utf-8'))
        self.assertFalse(payload['fullNavigation'])
        self.assertEqual(payload['content'].strip(), '<section>Directory</section>')
        self.assertIn('.route', payload['head'])
        self.assertEqual(payload['pageTitle'], 'Student & Class List')
        self.assertEqual(payload['messages'].strip(), '<div>Saved</div>')
        self.assertIn('window.ready', payload['scripts'])
        self.assertEqual(payload['url'], request.build_absolute_uri())
        self.assertIn('Cookie', partial['Vary'])
        self.assertIn('X-Portal-Navigation', partial['Vary'])

    def test_unmarked_page_requests_full_navigation_contract(self):
        response = HttpResponse('<html><body>No portal shell</body></html>', content_type='text/html')
        middleware = PortalNavigationMiddleware(lambda request: response)

        partial = middleware(self.factory.get('/', HTTP_X_PORTAL_NAVIGATION='1'))

        self.assertTrue(json.loads(partial.content.decode('utf-8'))['fullNavigation'])

    def test_normal_requests_and_error_responses_are_unchanged(self):
        response = HttpResponse('<html><body>Full page</body></html>', content_type='text/html')
        middleware = PortalNavigationMiddleware(lambda request: response)

        normal = middleware(self.factory.get('/'))
        forbidden_response = HttpResponse('Forbidden', status=403, content_type='text/html')
        forbidden = PortalNavigationMiddleware(lambda request: forbidden_response)(
            self.factory.get('/', HTTP_X_PORTAL_NAVIGATION='1')
        )

        self.assertIs(normal, response)
        self.assertIs(forbidden, forbidden_response)
