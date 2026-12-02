import json

from django.http import HttpResponse
from django.contrib.auth import get_user_model
from django.test import RequestFactory, SimpleTestCase, TestCase
from django.urls import reverse

from .middleware import PortalNavigationMiddleware
from .models import AccountProfile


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


class PortalShellRenderTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_superuser(
            username='portal-shell-admin',
            email='portal-shell-admin@example.com',
            password='pass123',
        )
        AccountProfile.objects.create(user=user, role='admin')
        self.client.force_login(user)

    def assert_application_shell_present(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="app-global-branding"')
        self.assertContains(response, 'id="sidebar"')
        self.assertContains(response, 'id="bottom-app-nav"')
        self.assertContains(response, 'id="main-content-area"')
        self.assertContains(response, 'portal/css/global.')
        self.assertContains(response, 'portal-navigation.')
        self.assertNotContains(response, 'id="app-splash"')

    def test_direct_dashboard_and_deep_link_requests_render_complete_shell(self):
        dashboard = self.client.get(reverse('dashboard'))
        self.assert_application_shell_present(dashboard)

        students = self.client.get(reverse('students'))
        self.assert_application_shell_present(students)

    def test_partial_navigation_returns_content_without_replacing_shell_contract(self):
        response = self.client.get(
            reverse('students'),
            HTTP_X_PORTAL_NAVIGATION='1',
        )

        self.assertEqual(response.status_code, 200)
        payload = response.json()
        self.assertFalse(payload['fullNavigation'])
        self.assertTrue(payload['content'].strip())
        self.assertNotIn('id="sidebar"', payload['content'])
        self.assertNotIn('id="bottom-app-nav"', payload['content'])
        self.assertNotIn('id="app-global-branding"', payload['content'])
