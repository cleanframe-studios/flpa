import html
import re

from django.contrib.auth import logout
from django.http import JsonResponse
from django.shortcuts import render
from django.utils.cache import patch_vary_headers

from .models import Teacher


def is_inactive_staff(user):
    return user.is_authenticated and Teacher.objects.filter(user_id=user.pk).exclude(
        status__iexact='Active',
    ).exists()


class InactiveStaffMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        if is_inactive_staff(request.user):
            logout(request)
            return render(request, 'portal/staff_inactive.html', status=403)
        return self.get_response(request)


def _marked_fragment(document, name):
    start_marker = '<!-- portal-navigation:{}:start -->'.format(name)
    end_marker = '<!-- portal-navigation:{}:end -->'.format(name)
    start = document.find(start_marker)
    if start < 0:
        return None
    start += len(start_marker)
    end = document.find(end_marker, start)
    if end < 0:
        return None
    return document[start:end]


def _page_heading(document):
    match = re.search(
        r'<h1\b(?=[^>]*\bid=["\']page-title["\'])[^>]*>(.*?)</h1>',
        document,
        flags=re.IGNORECASE | re.DOTALL,
    )
    if not match:
        return ''
    text = re.sub(r'<[^>]+>', ' ', match.group(1))
    return ' '.join(html.unescape(text).split())


class PortalNavigationMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        response = self.get_response(request)
        if (
            request.method != 'GET'
            or request.META.get('HTTP_X_PORTAL_NAVIGATION') not in ('1', 'true')
            or response.status_code != 200
            or getattr(response, 'streaming', False)
            or not response.get('Content-Type', '').lower().startswith('text/html')
        ):
            return response

        document = response.content.decode(response.charset or 'utf-8')
        content = _marked_fragment(document, 'content')
        if content is None:
            payload = {'version': 1, 'fullNavigation': True}
        else:
            page_title = _page_heading(document)
            payload = {
                'version': 1,
                'fullNavigation': False,
                'url': request.build_absolute_uri(),
                'content': content,
                'head': _marked_fragment(document, 'head') or '',
                'scripts': _marked_fragment(document, 'scripts') or '',
                'messages': _marked_fragment(document, 'messages') or '',
                'pageTitle': page_title,
                'title': (
                    '{} | Future Leaders Private Academy'.format(page_title)
                    if page_title
                    else 'Future Leaders Private Academy'
                ),
            }

        partial_response = JsonResponse(payload)
        for header, value in response.headers.items():
            if header.lower() not in {'content-type', 'content-length', 'content-encoding', 'vary'}:
                partial_response[header] = value
        for name, morsel in response.cookies.items():
            partial_response.cookies[name] = morsel.value
            for attribute, value in morsel.items():
                if value:
                    partial_response.cookies[name][attribute] = value
        if response.get('Vary'):
            partial_response['Vary'] = response['Vary']
        partial_response['Cache-Control'] = 'no-store'
        patch_vary_headers(partial_response, ('X-Portal-Navigation',))
        return partial_response
