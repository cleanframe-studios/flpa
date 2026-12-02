import datetime
import io
import re
import os
import tempfile
from decimal import Decimal
from unittest.mock import patch

from django.contrib.auth import authenticate, get_user_model
from django.core.management import call_command
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from .models import AcademicSession, AcademicTerm, AcademicWeek, AdmissionApplicationBatch, AdmissionCampaign, Applicant, Attendance, AttendanceRegister, AccountProfile, AuditLog, CBTAttempt, CBTExam, CBTQuestion, CBTResponse, ClassRoom, ClassRoomSubject, ClassResultStatus, FeePayment, FeeStructure, FeeStructureItem, Message, MessageRecipient, Notification, Parent, ParentLedgerEntry, ParentPaymentAccount, PasswordResetOTP, ResultAccessFee, Student, StudentBirthdayCelebration, StudentExamSession, Subject, SubjectResult, StudentFeeAccount, StudentTermRecord, Teacher, TermEnrollment
from .utils import send_branded_email, send_registration_email
from .views import parent_payable_charges, create_portal_account, provision_admission_accounts, provision_batch_admission_accounts, credit_parent_balance, pay_fee_account_balance_from_wallet, pay_result_access_fee_from_wallet, get_or_create_result_access_fee, student_result_access_status, InsufficientBalanceError, ChargeAlreadySettledError, DuplicateReferenceError


class LoginInteractionTests(TestCase):
    def test_login_has_caps_lock_warning_and_password_visibility_toggle(self):
        response = self.client.get(reverse('login'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'class="max-w-xl w-full"')
        self.assertContains(response, 'id="caps-lock-warning"')
        self.assertContains(response, 'Caps Lock is on.')
        self.assertContains(response, 'id="password-visibility-toggle"')
        self.assertContains(response, 'aria-label="Show password"')
        self.assertContains(response, 'name="remember_me"')
        self.assertContains(response, 'remember-me-indicator')
        self.assertContains(response, 'remember-me-checkbox:checked')

    def test_authenticated_pages_show_custom_sign_out_confirmation(self):
        user = get_user_model().objects.create_user(username='signout-confirm-user', password='pass123')
        self.client.force_login(user)

        response = self.client.get(reverse('inbox'))

        self.assertContains(response, 'data-portal-confirm-link')
        self.assertContains(response, 'data-confirm-title="Sign out?"')
        self.assertContains(response, 'Are you sure you want to sign out?')
        self.assertContains(response, 'id="portal-confirm-modal"')
        self.assertContains(response, 'window.location.assign(href)')
        self.assertEqual(response.content.count(b'href="/logout/"'), 2)

    def test_login_returns_to_safe_birthday_link_after_authentication(self):
        user = get_user_model().objects.create_user(username='birthday-link-user', password='pass123')
        target = '/birthdays/12/2026/'
        self.client.get(reverse('login'), {'next': target})

        response = self.client.post(reverse('login'), {
            'username': user.username,
            'password': 'pass123',
            'next': target,
        })

        self.assertRedirects(response, target, fetch_redirect_response=False)

    def test_login_rejects_external_next_redirect(self):
        user = get_user_model().objects.create_user(username='safe-login-user', password='pass123')

        response = self.client.post(reverse('login'), {
            'username': user.username,
            'password': 'pass123',
            'next': 'https://evil.example/steal',
        })

        self.assertRedirects(response, reverse('dashboard'), fetch_redirect_response=False)

    def test_login_trims_whitespace_around_parent_id(self):
        parent_id = 'FLA/PAR/2026/024'
        user = get_user_model().objects.create_user(username=parent_id, password='hopper')
        Parent.objects.create(
            parent_id=parent_id,
            first_name='Grace',
            last_name='Hopper',
            phone_number='08034561234',
            sex='Female',
            marital_status='Married',
            address='Address',
            state='Lagos',
            lga='Ikeja',
            status='Active',
            user=user,
        )
        AccountProfile.objects.create(user=user, role='parent')

        response = self.client.post(reverse('login'), {
            'username': f' {parent_id} ',
            'password': 'hopper',
        })

        self.assertRedirects(response, reverse('parent_dashboard'), fetch_redirect_response=False)
        self.assertEqual(int(self.client.session['_auth_user_id']), user.pk)

    def test_login_accepts_lowercase_parent_id_and_uses_parent_dashboard(self):
        parent_id = 'FLA/PAR/2026/074'
        user = get_user_model().objects.create_user(username=parent_id, password='hopper')
        Parent.objects.create(
            parent_id=parent_id,
            first_name='Grace',
            last_name='Hopper',
            phone_number='08034561235',
            sex='Female',
            marital_status='Married',
            address='Address',
            state='Lagos',
            lga='Ikeja',
            status='Active',
            user=user,
        )
        AccountProfile.objects.create(user=user, role='parent')

        response = self.client.post(reverse('login'), {
            'username': parent_id.lower(),
            'password': 'hopper',
        })

        self.assertRedirects(response, reverse('parent_dashboard'), fetch_redirect_response=False)
        self.assertEqual(int(self.client.session['_auth_user_id']), user.pk)


class CharacterSkillsModalTests(TestCase):
    def test_rating_dialog_is_accessible_and_closed_on_initial_render(self):
        user = get_user_model().objects.create_superuser(
            username='character-skills-admin',
            email='character-skills-admin@example.com',
            password='pass123',
        )
        self.client.force_login(user)

        response = self.client.get(reverse('character_skills'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="rating-modal"')
        self.assertContains(response, '<script data-portal-script-scope>')
        self.assertContains(response, 'role="dialog"')
        self.assertContains(response, 'aria-modal="true"')
        self.assertContains(response, 'aria-hidden="true"')
        self.assertContains(response, 'aria-labelledby="rating-category rating-student"')


class GeneralMessagingDropdownTests(TestCase):
    def test_priority_uses_custom_dropdown_after_full_or_partial_page_load(self):
        user = get_user_model().objects.create_user(username='messaging-dropdown-admin', password='pass123')
        AccountProfile.objects.create(user=user, role='admin')
        self.client.force_login(user)

        response = self.client.get(reverse('general_messaging'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'name="priority" data-dropdown-variant="priority"')
        self.assertContains(response, 'function initializePriorityDropdown()')
        self.assertContains(response, 'window.customizePortalSelect(prioritySelect)')


class InboxReadStateTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='inbox-reader', password='pass123')
        self.sender = get_user_model().objects.create_user(username='inbox-sender', password='pass123')
        self.message = Message.objects.create(sender=self.sender, subject='School update', body='Please read this update.')
        self.recipient = MessageRecipient.objects.create(message=self.message, recipient_user=self.user)
        self.url = reverse('inbox')
        self.client.force_login(self.user)

    def test_opening_inbox_does_not_mark_unopened_messages_read(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="portal-confirm-modal"')
        self.assertContains(response, 'data-confirm-message="Clear your entire inbox? This cannot be undone."')
        self.recipient.refresh_from_db()
        self.assertFalse(self.recipient.is_read)
        self.assertEqual(response.context['unread_inbox_count'], 1)

    def test_inbox_message_with_action_url_exposes_its_destination(self):
        self.message.action_url = '/birthdays/12/2026/'
        self.message.save(update_fields=['action_url'])

        response = self.client.get(self.url)

        self.assertContains(response, 'href="/birthdays/12/2026/"')
        self.assertContains(response, 'data-birthday-surprise')
        self.assertContains(response, 'Open birthday surprise')
        self.assertContains(response, 'A celebration made for you')
        self.assertContains(response, 'aria-label="Open your birthday surprise"')
        self.assertContains(response, "X-Requested-With': 'XMLHttpRequest'")
        self.assertContains(response, 'modal.classList.add(\'opacity-100\')')
        self.assertContains(response, 'birthdaySlideDuration = 8500')
        self.assertContains(response, 'showBirthdayScene(modal, activeScene + 1)')

    def test_opened_message_read_state_persists_after_fresh_login(self):
        response = self.client.post(
            self.url,
            {'action': 'mark_read', 'recipient_id': self.recipient.pk},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'success': True, 'unread_count': 0})
        self.recipient.refresh_from_db()
        self.assertTrue(self.recipient.is_read)

        self.client.logout()
        self.client.force_login(self.user)
        inbox_response = self.client.get(self.url)

        self.assertEqual(inbox_response.context['unread_inbox_count'], 0)
        self.recipient.refresh_from_db()
        self.assertTrue(self.recipient.is_read)


class ParentAttendanceHistoryTests(TestCase):
    def setUp(self):
        self.session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        self.classroom = ClassRoom.objects.create(
            name='Primary 4',
            section='Primary',
            level_number=4,
        )
        self.parent = Parent.objects.create(
            first_name='Grace',
            last_name='Lovelace',
            phone_number='08000000000',
            sex='Female',
            marital_status='Married',
            address='Address',
            state='Lagos',
            lga='Ikeja',
        )
        self.user = get_user_model().objects.create_user(
            username='parent-attendance-history',
            password='pass123',
        )
        self.parent.user = self.user
        self.parent.save(update_fields=['user'])
        AccountProfile.objects.create(user=self.user, role='parent')
        self.student = Student.objects.create(
            first_name='Ada',
            last_name='Lovelace',
            sex='Female',
            date_of_birth='2015-01-01',
            state_of_origin='Lagos',
            lga_of_origin='Ikeja',
            program='Primary (PRY)',
            current_class=self.classroom,
            parent=self.parent,
        )
        self.client.force_login(self.user)

    def test_history_groups_attendance_periods_into_one_daily_row_and_paginates(self):
        today = timezone.localdate()
        for day_offset in range(11):
            attendance_date = today - datetime.timedelta(days=day_offset)
            register = AttendanceRegister.objects.create(
                classroom=self.classroom,
                session=self.session,
                date=attendance_date,
            )
            morning_status = 'Present'
            afternoon_status = 'Absent' if day_offset == 0 else 'Present'
            Attendance.objects.create(
                register=register,
                student=self.student,
                classroom=self.classroom,
                session=self.session,
                date=attendance_date,
                period='morning',
                status=morning_status,
            )
            Attendance.objects.create(
                register=register,
                student=self.student,
                classroom=self.classroom,
                session=self.session,
                date=attendance_date,
                period='afternoon',
                status=afternoon_status,
            )

        first_page = self.client.get(reverse('parent_dashboard'))

        self.assertEqual(first_page.status_code, 200)
        self.assertEqual(first_page.context['attendance_page'].paginator.count, 11)
        self.assertEqual(len(first_page.context['attendance_data']), 10)
        self.assertContains(first_page, '11 daily records')
        self.assertContains(first_page, 'Morning: Present · Afternoon: Absent')
        self.assertContains(first_page, 'h-[min(55vh,32rem)]')
        self.assertContains(first_page, 'aria-label="Attendance history pagination"')
        self.assertContains(first_page, 'Page 1 of 2')
        self.assertNotContains(first_page, 'Latest 100 records')

        second_page = self.client.get(reverse('parent_dashboard'), {'attendance_page': 2})
        self.assertEqual(second_page.context['attendance_page'].number, 2)
        self.assertEqual(len(second_page.context['attendance_data']), 1)
        self.assertContains(second_page, 'Page 2 of 2')


class StudentBirthdayAutomationTests(TestCase):
    def setUp(self):
        self.today = timezone.localdate()
        self.teacher_user = get_user_model().objects.create_user(
            username='birthday-teacher',
            email='birthday-teacher@example.com',
            password='pass123',
        )
        AccountProfile.objects.create(user=self.teacher_user, role='teacher')
        self.teacher = Teacher.objects.create(
            first_name='Amara',
            last_name='Teacher',
            phone_number='+2348012345671',
            email='birthday-teacher@example.com',
            user=self.teacher_user,
        )
        self.principal_user = get_user_model().objects.create_user(
            username='birthday-principal',
            email='principal@example.com',
            password='pass123',
        )
        AccountProfile.objects.create(user=self.principal_user, role='principal')
        self.parent_user = get_user_model().objects.create_user(
            username='birthday-parent',
            email='parent-birthday@example.com',
            password='pass123',
        )
        AccountProfile.objects.create(user=self.parent_user, role='parent')
        self.parent = Parent.objects.create(
            name='Ada Parent',
            phone_number='+2348012345672',
            sex='Female',
            email='parent-birthday@example.com',
            marital_status='Married',
            address='Test address',
            state='Lagos',
            lga='Ikeja',
            user=self.parent_user,
        )
        self.student_user = get_user_model().objects.create_user(
            username='birthday-student',
            email='student-birthday@example.com',
            password='pass123',
        )
        AccountProfile.objects.create(user=self.student_user, role='student')
        self.classroom = ClassRoom.objects.create(
            name='Birthday Primary 4',
            section='Primary',
            level_number=4,
            class_teacher=self.teacher,
        )
        self.student = Student.objects.create(
            first_name='Ada',
            last_name='Lovelace',
            sex='Female',
            date_of_birth=self._birthday_for(self.today),
            state_of_origin='Lagos',
            lga_of_origin='Ikeja',
            program='Primary (PRY)',
            current_class=self.classroom,
            parent=self.parent,
            user=self.student_user,
        )

    @staticmethod
    def _birthday_for(day):
        return day.replace(year=day.year - 10)

    @patch('portal.management.commands.send_student_birthday_notifications.send_branded_email')
    @patch('portal.views._send_message')
    def test_day_before_sends_class_teacher_reminder_once(self, send_message, send_email):
        tomorrow = self.today + datetime.timedelta(days=1)
        self.student.date_of_birth = self._birthday_for(tomorrow)
        self.student.save(update_fields=['date_of_birth'])

        call_command('send_student_birthday_notifications', date=self.today.isoformat())
        call_command('send_student_birthday_notifications', date=self.today.isoformat())

        celebration = StudentBirthdayCelebration.objects.get(student=self.student, year=tomorrow.year)
        self.assertIsNotNone(celebration.teacher_reminder_sent_at)
        send_message.assert_called_once()
        self.assertEqual(send_message.call_args.args[3], 'Important')
        self.assertEqual(send_message.call_args.args[4], [self.teacher_user])
        self.assertEqual(send_message.call_args.kwargs['action_url'], reverse(
            'teacher_birthday_wish',
            kwargs={'student_id': self.student.pk, 'year': tomorrow.year},
        ))
        self.assertFalse(send_message.call_args.kwargs['send_email'])
        self.assertEqual(send_email.call_count, 1)
        self.assertEqual(send_email.call_args.kwargs['recipient'], self.teacher.email)

    @patch('portal.management.commands.send_student_birthday_notifications.send_branded_email')
    @patch('portal.views._send_message')
    def test_birthday_sends_family_and_staff_messages_and_email_once(self, send_message, send_email):
        celebration = StudentBirthdayCelebration.objects.create(
            student=self.student,
            year=self.today.year,
            favourite_colour='blue',
            teacher_wish='Keep asking wonderful questions!',
        )

        call_command('send_student_birthday_notifications', date=self.today.isoformat())
        call_command('send_student_birthday_notifications', date=self.today.isoformat())

        celebration.refresh_from_db()
        self.assertIsNotNone(celebration.birthday_notified_at)
        self.assertEqual(send_message.call_count, 3)
        recipients = [call.args[4] for call in send_message.call_args_list]
        self.assertIn([self.parent_user], recipients)
        self.assertIn([self.student_user], recipients)
        self.assertIn([self.teacher_user, self.principal_user], recipients)
        self.assertEqual(send_email.call_count, 3)
        emailed_users = {call.kwargs['recipient'] for call in send_email.call_args_list}
        self.assertEqual(emailed_users, {
            self.parent.email,
            self.teacher.email,
            self.principal_user.email,
        })
        family_call = next(call for call in send_message.call_args_list if call.args[4] == [self.parent_user])
        self.assertEqual(
            family_call.kwargs['action_url'],
            reverse('birthday_celebration', kwargs={'student_id': self.student.pk, 'year': self.today.year}),
        )

    def test_teacher_can_submit_wish_and_parent_can_open_birthday_story(self):
        celebration = StudentBirthdayCelebration.objects.create(
            student=self.student,
            year=self.today.year,
            birthday_notified_at=timezone.now(),
        )
        self.client.force_login(self.teacher_user)
        wish_url = reverse(
            'teacher_birthday_wish',
            kwargs={'student_id': self.student.pk, 'year': self.today.year},
        )
        wish_page = self.client.get(wish_url)
        self.assertEqual(wish_page.status_code, 200)
        self.assertContains(wish_page, 'pt-[calc(env(safe-area-inset-top)+4.75rem)]')
        self.assertContains(wish_page, 'max-h-[calc(100dvh-env(safe-area-inset-top)-env(safe-area-inset-bottom)-5.75rem)]')
        self.assertContains(wish_page, 'overflow-hidden bg-slate-950/65')
        self.assertContains(wish_page, 'overflow-y-auto overscroll-contain rounded-3xl')
        self.assertContains(wish_page, 'bg-gradient-to-br from-blue-950 via-blue-800 to-blue-700')
        self.assertContains(wish_page, 'bg-gradient-to-r from-blue-800 to-blue-600')
        self.assertNotContains(wish_page, '🎂')
        self.assertContains(wish_page, 'aria-label="Close birthday wish and return to inbox"')
        self.assertContains(wish_page, 'Save birthday wish')

        response = self.client.post(wish_url, {
            'favourite_colour': 'blue',
            'teacher_wish': 'Keep shining brightly!',
        }, follow=True)
        self.assertRedirects(response, reverse('inbox'))
        self.assertContains(response, 'Your birthday wish has been saved for the celebration.')
        self.assertContains(response, 'My Inbox')
        celebration.refresh_from_db()
        self.assertEqual(celebration.favourite_colour, 'blue')
        self.assertEqual(celebration.teacher_wish, 'Keep shining brightly!')
        self.assertEqual(celebration.teacher_submitted_by, self.teacher_user)

        submitted_page = self.client.get(wish_url)
        self.assertContains(submitted_page, 'Birthday wish already submitted')
        self.assertContains(submitted_page, 'Keep shining brightly!')
        self.assertNotContains(submitted_page, 'name="teacher_wish"')
        duplicate_response = self.client.post(wish_url, {
            'favourite_colour': 'purple',
            'teacher_wish': 'Keep shining brightly and wonderfully!',
        }, follow=True)
        self.assertRedirects(duplicate_response, reverse('inbox'))
        self.assertContains(duplicate_response, 'A birthday wish has already been submitted for this student.')
        celebration.refresh_from_db()
        self.assertEqual(celebration.favourite_colour, 'blue')
        self.assertEqual(celebration.teacher_wish, 'Keep shining brightly!')
        self.assertEqual(celebration.teacher_submitted_by, self.teacher_user)

        self.client.force_login(self.parent_user)
        story_url = reverse(
            'birthday_celebration',
            kwargs={'student_id': self.student.pk, 'year': self.today.year},
        )
        response = self.client.get(story_url)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Keep shining brightly!')
        self.assertContains(response, 'From your school family')
        self.assertContains(response, 'A celebration made for you')
        self.assertContains(response, 'birthday-orbit')
        self.assertContains(response, 'data-birthday-modal')
        self.assertContains(response, '--birthday-gradient-start:#1e3a8a')
        self.assertContains(response, '--birthday-gradient-end:#2563eb')
        self.assertContains(response, 'data-next-label>Next')
        self.assertContains(response, 'Thank you for being you.')
        self.assertContains(response, 'data-birthday-confetti')
        self.assertContains(response, 'data-birthday-slide-progress')
        self.assertContains(response, 'birthday-slide-left 1050ms')
        self.assertContains(response, 'birthday-slide-soft-zoom 1150ms')
        self.assertContains(response, 'slideDuration = 8500')
        self.assertContains(response, 'showBirthdayScene(activeScene + 1), slideDuration')
        self.assertNotContains(response, 'data-scene-counter')
        self.assertNotContains(response, 'data-scene-dot')
        self.assertNotContains(response, 'Back to inbox')
        self.assertNotContains(response, 'Celebrate again')
        self.assertEqual(response.content.count(b'data-birthday-scene data-scene-motion='), 5)

        partial_response = self.client.get(
            story_url,
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertEqual(partial_response.status_code, 200)
        self.assertTemplateUsed(partial_response, 'portal/partials/birthday_celebration_modal.html')
        self.assertNotContains(partial_response, '<html')
        self.assertContains(partial_response, 'data-birthday-modal')
        self.assertContains(partial_response, 'data-next-birthday-scene')

    @patch('portal.utils.send_push_notification_to_user', return_value=(1, 0))
    def test_birthday_message_push_opens_the_celebration(self, send_push):
        from portal.views import _send_message

        celebration_url = reverse(
            'birthday_celebration',
            kwargs={'student_id': self.student.pk, 'year': self.today.year},
        )
        _send_message(
            None,
            'Happy birthday, Ada!',
            'Your school is celebrating you.',
            'Important',
            [self.parent_user],
            action_url=celebration_url,
            send_email=False,
        )

        send_push.assert_called_once()
        self.assertEqual(send_push.call_args.kwargs['link'], celebration_url)

    @override_settings(VAPID_PUBLIC_KEY='', VAPID_PRIVATE_KEY='')
    def test_push_without_vapid_configuration_reports_failure(self):
        from .utils import send_push_notification_to_user

        result = send_push_notification_to_user(
            self.parent_user,
            'Happy birthday!',
            'A birthday surprise is waiting.',
        )

        self.assertEqual(result, (0, 1))

    def test_unselected_and_light_favourite_colours_have_readable_themes(self):
        celebration = StudentBirthdayCelebration.objects.create(
            student=self.student,
            year=self.today.year,
            birthday_notified_at=timezone.now(),
        )
        self.client.force_login(self.parent_user)
        url = reverse(
            'birthday_celebration',
            kwargs={'student_id': self.student.pk, 'year': self.today.year},
        )

        blue_response = self.client.get(url)
        self.assertContains(blue_response, '--birthday-gradient-start:#1e3a8a')
        self.assertContains(blue_response, '--birthday-gradient-end:#2563eb')
        self.assertContains(blue_response, '--birthday-text-colour:#ffffff')

        celebration.favourite_colour = 'white'
        celebration.save(update_fields=['favourite_colour'])
        white_response = self.client.get(url)
        self.assertContains(white_response, '--birthday-gradient-start:#f8fafc')
        self.assertContains(white_response, '--birthday-gradient-end:#cbd5e1')
        self.assertContains(white_response, '--birthday-text-colour:#0f172a')

    def test_student_outside_primary_four_and_six_cannot_open_story(self):
        self.classroom.level_number = 3
        self.classroom.name = 'Birthday Primary 3'
        self.classroom.save(update_fields=['level_number', 'name'])
        StudentBirthdayCelebration.objects.create(
            student=self.student,
            year=self.today.year,
            birthday_notified_at=timezone.now(),
        )
        self.client.force_login(self.student_user)

        response = self.client.get(reverse(
            'birthday_celebration',
            kwargs={'student_id': self.student.pk, 'year': self.today.year},
        ))

        self.assertEqual(response.status_code, 403)


class PasswordResetOTPTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='parent-reset-user',
            email='parent@example.com',
            password='OldPassword!2025',
        )
        self.parent = Parent.objects.create(
            parent_id='FLA/PAR/2025/001',
            name='Test Parent',
            phone_number='+2348012345678',
            sex='Male',
            email='parent@example.com',
            marital_status='Married',
            address='Test address',
            state='Lagos',
            lga='Ikeja',
            user=self.user,
        )
        self.url = reverse('forgot_password')

    def test_reset_stages_have_animated_transition_shell(self):
        response = self.client.get(self.url)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-password-reset-stage')
        self.assertContains(response, 'password-reset-stage-in')
        self.assertContains(response, 'password-reset-stage-out')

    @patch('portal.views.send_branded_email', return_value=True)
    def test_parent_can_verify_email_otp_and_reset_password(self, send_email):
        request_response = self.client.post(self.url, {
            'action': 'request_code',
            'role': 'parent',
            'identifier': self.parent.parent_id,
            'email': 'parent@example.com',
        })

        self.assertRedirects(request_response, f'{self.url}?step=verify')
        send_email.assert_called_once()
        code = send_email.call_args.kwargs['details']['Verification code']
        challenge = PasswordResetOTP.objects.get(user=self.user)
        self.assertNotEqual(challenge.code_hash, code)
        self.assertEqual(send_email.call_args.args[0], 'parent@example.com')

        verify_response = self.client.post(self.url, {'action': 'verify_code', 'otp': code})
        self.assertRedirects(verify_response, f'{self.url}?step=reset')
        self.assertIsNotNone(PasswordResetOTP.objects.get(pk=challenge.pk).verified_at)

        reset_response = self.client.post(self.url, {
            'action': 'reset_password',
            'password': 'NewStrongPassword!2026',
            'confirm_password': 'NewStrongPassword!2026',
        })
        self.assertRedirects(reset_response, reverse('login'))
        self.assertTrue(get_user_model().objects.get(pk=self.user.pk).check_password('NewStrongPassword!2026'))
        self.assertTrue(PasswordResetOTP.objects.get(pk=challenge.pk).is_used)

    @patch('portal.views.send_branded_email', return_value=True)
    def test_staff_can_request_code_using_staff_id(self, send_email):
        staff_user = get_user_model().objects.create_user(
            username='staff-reset-user', email='staff@example.com', password='OldPassword!2025',
        )
        Teacher.objects.create(
            staff_id='FLA/2025/STF/001',
            first_name='Staff',
            last_name='Member',
            phone_number='+2348098765432',
            email='staff@example.com',
            user=staff_user,
        )

        response = self.client.post(self.url, {
            'action': 'request_code',
            'role': 'staff',
            'identifier': 'FLA/2025/STF/001',
            'email': 'staff@example.com',
        })

        self.assertRedirects(response, f'{self.url}?step=verify')
        self.assertTrue(PasswordResetOTP.objects.filter(user=staff_user).exists())
        self.assertEqual(send_email.call_args.args[0], 'staff@example.com')

    @patch('portal.views.send_branded_email', return_value=True)
    def test_unknown_account_gets_same_verification_step_without_email(self, send_email):
        response = self.client.post(self.url, {
            'action': 'request_code',
            'role': 'parent',
            'identifier': 'unknown-parent',
            'email': 'parent@example.com',
        })

        self.assertRedirects(response, f'{self.url}?step=verify')
        verify_page = self.client.get(response.url)
        self.assertEqual(verify_page.context['step'], 'verify')
        send_email.assert_not_called()
        self.assertFalse(PasswordResetOTP.objects.exists())

    @patch('portal.views.send_branded_email', return_value=True)
    def test_code_requests_are_limited_per_account(self, send_email):
        request_data = {
            'action': 'request_code',
            'role': 'parent',
            'identifier': self.parent.parent_id,
            'email': 'parent@example.com',
        }
        for _ in range(4):
            self.client.post(self.url, request_data)

        self.assertEqual(send_email.call_count, 3)
        self.assertEqual(PasswordResetOTP.objects.filter(user=self.user).count(), 3)

    @patch('portal.views.send_branded_email', return_value=True)
    def test_otp_expires_and_invalid_attempts_are_limited(self, send_email):
        self.client.post(self.url, {
            'action': 'request_code',
            'role': 'parent',
            'identifier': self.parent.parent_id,
            'email': 'parent@example.com',
        })
        challenge = PasswordResetOTP.objects.get(user=self.user)

        for _ in range(5):
            self.client.post(self.url, {'action': 'verify_code', 'otp': '000000'})
        challenge.refresh_from_db()
        self.assertEqual(challenge.attempts, 5)
        self.assertIsNone(challenge.verified_at)

        self.client.post(self.url, {
            'action': 'request_code',
            'role': 'parent',
            'identifier': self.parent.parent_id,
            'email': 'parent@example.com',
        })
        renewed = PasswordResetOTP.objects.filter(user=self.user, is_used=False).first()
        renewed.expires_at = timezone.now() - datetime.timedelta(seconds=1)
        renewed.save(update_fields=['expires_at'])
        expired_response = self.client.post(self.url, {'action': 'verify_code', 'otp': '123456'})
        self.assertRedirects(expired_response, f'{self.url}?step=verify')
        renewed.refresh_from_db()
        self.assertIsNone(renewed.verified_at)


class StudentDirectoryTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_user(username='directory-user', password='pass123')
        self.client.force_login(user)
        self.students = []
        for index in range(12):
            self.students.append(Student.objects.create(
                student_id=f'DIR-{index:03d}',
                lin=f'LIN-{index:03d}',
                first_name=f'First {index:02d}',
                last_name=f'Family {index:02d}',
                sex='Female',
                date_of_birth=datetime.date(2018, 1, 1),
                state_of_origin='Lagos',
                lga_of_origin=f'LGA {index:02d}',
                program='Primary (PRY)',
            ))

    def test_directory_is_surname_ordered_and_has_ten_students_per_page(self):
        response = self.client.get(reverse('students'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context['students']), 10)
        self.assertEqual(response.context['page_obj'].paginator.count, 12)
        self.assertEqual(response.context['students'][0], self.students[0])
        self.assertContains(response, 'Page 1 of 2')
        self.assertContains(response, reverse('student_profile', args=[self.students[0].pk]))

        second_page = self.client.get(reverse('students'), {'page': 2})
        self.assertEqual(len(second_page.context['students']), 2)
        self.assertEqual(second_page.context['students'][0], self.students[10])

    def test_ajax_directory_request_returns_only_results_partial(self):
        response = self.client.get(
            reverse('students'), {'q': 'family', 'page': 2},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'student-directory-table')
        self.assertContains(response, 'data-directory-page')
        self.assertContains(response, 'aria-current="page">2</span>')
        self.assertNotContains(response, 'student-directory-search-form')
        self.assertNotContains(response, 'app-global-branding')

    def test_student_profile_hides_phone_and_email(self):
        student = self.students[0]
        student.phone_number = '555-0100'
        student.email = 'student@example.com'
        student.save(update_fields=['phone_number', 'email'])

        response = self.client.get(reverse('student_profile', args=[student.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'Phone Number')
        self.assertNotContains(response, 'Email Address')
        self.assertNotContains(response, 'name="phone_number"')
        self.assertNotContains(response, 'name="email"')
        self.assertNotContains(response, student.phone_number)
        self.assertNotContains(response, student.email)

    def test_search_matches_names_student_id_and_lin_case_insensitively(self):
        full_name = self.client.get(reverse('students'), {'q': 'FIRST 07 FAMILY 07'})
        student_id = self.client.get(reverse('students'), {'q': 'dir-007'})
        learner_id = self.client.get(reverse('students'), {'q': 'lin-007'})

        for response in (full_name, student_id, learner_id):
            self.assertEqual(response.status_code, 200)
            self.assertEqual(list(response.context['students']), [self.students[7]])

    def test_search_paginates_matches_and_out_of_range_page_uses_last_page(self):
        first_page = self.client.get(reverse('students'), {'q': 'family', 'page': 1})
        second_page = self.client.get(reverse('students'), {'q': 'family', 'page': 2})
        out_of_range = self.client.get(reverse('students'), {'page': 999})

        self.assertEqual(len(first_page.context['students']), 10)
        self.assertEqual(len(second_page.context['students']), 2)
        self.assertEqual(second_page.context['page_obj'].number, 2)
        self.assertEqual(len(out_of_range.context['students']), 2)
        self.assertEqual(out_of_range.context['page_obj'].number, 2)

    def test_duplicate_surnames_sort_by_first_name_and_empty_search_has_no_pages(self):
        later_first_name = Student.objects.create(
            student_id='DUP-002', first_name='Zoe', last_name='Shared', sex='Female',
            date_of_birth=datetime.date(2018, 1, 1), state_of_origin='Lagos',
            lga_of_origin='Ikeja', program='Primary (PRY)',
        )
        earlier_first_name = Student.objects.create(
            student_id='DUP-001', first_name='Ada', last_name='Shared', sex='Female',
            date_of_birth=datetime.date(2018, 1, 1), state_of_origin='Lagos',
            lga_of_origin='Ikeja', program='Primary (PRY)',
        )
        ordered = self.client.get(reverse('students'), {'q': 'shared'})
        empty = self.client.get(reverse('students'), {'q': 'no matching student'})

        self.assertEqual(list(ordered.context['students']), [earlier_first_name, later_first_name])
        self.assertEqual(empty.context['page_obj'].paginator.count, 0)
        self.assertContains(empty, 'No students found matching your search.')

    def test_print_data_returns_all_matching_statuses_across_pages(self):
        response = self.client.get(reverse('students'), {
            'print_data': '1', 'status': 'Student', 'q': 'family', 'page': 2,
        })

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.json()['students']), 12)


class ParentDirectoryTests(TestCase):
    def setUp(self):
        user = get_user_model().objects.create_superuser(
            username='parent-directory-admin',
            email='admin@example.com',
            password='pass123',
        )
        self.client.force_login(user)
        self.parents = []
        for index in range(12):
            self.parents.append(Parent.objects.create(
                first_name=f'Parent {index:02d}',
                last_name=f'Family {index:02d}',
                phone_number=f'0809000{index:04d}',
                sex='Female',
                marital_status='Married',
                address=f'{index} Main Street',
                state='Lagos',
                lga=f'LGA {index:02d}',
            ))

    def test_add_parent_state_options_initialize_after_search_input(self):
        response = self.client.get(reverse('parents'))
        content = response.content.decode()

        self.assertEqual(response.status_code, 200)
        setup_position = content.index(
            "document.querySelectorAll('#parentModal .custom-parent-select').forEach(setupParentCombobox);"
        )
        populate_position = content.index('populateAddParentStateOptions();')
        self.assertLess(setup_position, populate_position)
        self.assertIn('"Lagos":["Agege"', content)

    def test_directory_shows_ten_parents_per_page(self):
        response = self.client.get(reverse('parents'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context['parents']), 10)
        self.assertEqual(response.context['page_obj'].paginator.count, 12)
        self.assertContains(response, 'Page 1 of 2')
        self.assertContains(response, 'data-parent-directory-page')

        second_page = self.client.get(reverse('parents'), {'page': 2})
        self.assertEqual(len(second_page.context['parents']), 2)
        self.assertEqual(second_page.context['page_obj'].number, 2)

    def test_search_matches_parent_name_phone_and_linked_student(self):
        classroom = ClassRoom.objects.create(name='Primary 1', section='Primary', level_number=1)
        self.parents[7].first_name = 'SpecialGuardian'
        self.parents[7].save(update_fields=['first_name', 'name'])
        student = Student.objects.create(
            first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01',
            state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)',
            current_class=classroom, parent=self.parents[7],
        )

        name_response = self.client.get(reverse('parents'), {'q': 'SpecialGuardian Family'})
        phone_response = self.client.get(reverse('parents'), {'q': self.parents[7].phone_number})
        child_response = self.client.get(reverse('parents'), {'q': 'Ada Lovelace'})

        for response in (name_response, phone_response, child_response):
            self.assertEqual(response.status_code, 200)
            self.assertEqual(list(response.context['parents']), [self.parents[7]])
        self.assertEqual(student.parent, self.parents[7])

    def test_ajax_request_returns_only_parent_results_partial(self):
        response = self.client.get(
            reverse('parents'), {'q': 'family', 'page': 2},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'data-parent-directory-page')
        self.assertContains(response, 'aria-current="page">2</span>')
        self.assertNotContains(response, 'parent-directory-search-form')
        self.assertNotContains(response, 'app-global-branding')


class ResendEmailTests(TestCase):
    @override_settings(PORTAL_BASE_URL='https://flpa.sch.ng')
    @patch.dict(os.environ, {'RESEND_API_KEY': 'test-resend-key'})
    @patch('portal.utils.requests.post')
    def test_branded_sender_uses_verified_domain_and_rendered_template(self, post):
        post.return_value.raise_for_status.return_value = None

        sent = send_branded_email(
            recipient='parent@example.com', subject='Application received',
            heading='Application received', greeting='Parent',
            paragraphs=['We received the application.'],
            details={'Application number': 'FLA-TEST'},
        )

        self.assertTrue(sent)
        payload = post.call_args.kwargs['json']
        self.assertEqual(payload['from'], 'Future Leaders Private Academy <notifications@flpa.sch.ng>')
        self.assertIn('FLA-TEST', payload['html'])
        self.assertEqual(post.call_args.kwargs['headers']['Authorization'], 'Bearer test-resend-key')

    @patch.dict(os.environ, {'RESEND_API_KEY': 'test-resend-key'})
    @patch('portal.utils.requests.post', side_effect=__import__('requests').RequestException('offline'))
    def test_resend_failure_returns_false_without_raising(self, _post):
        self.assertFalse(send_branded_email(
            recipient='parent@example.com', subject='Test', heading='Test',
            greeting='Parent', paragraphs=['Message'],
        ))

    @patch.dict(os.environ, {'RESEND_API_KEY': 'test-resend-key'})
    @patch('portal.utils.requests.post')
    def test_invalid_recipient_is_skipped(self, post):
        self.assertFalse(send_branded_email(
            recipient='not-an-email', subject='Test', heading='Test',
            greeting='Parent', paragraphs=['Message'],
        ))
        post.assert_not_called()

    @patch.dict(os.environ, {'RESEND_API_KEY': 'test-resend-key'})
    @patch('portal.utils.requests.post', side_effect=__import__('requests').RequestException('offline'))
    @patch('portal.views.threading.Thread')
    def test_single_application_saves_and_redirects_before_email_task_runs(self, thread, post):
        registrar_client, _ = self._make_admission_client()

        response = registrar_client.post(reverse('apply_admission'), self._application_form_data(), follow=True)

        self.assertEqual(response.status_code, 200)
        applicant = Applicant.objects.get(parent_email='parent@example.com')
        self.assertEqual(response.redirect_chain[-1][0], reverse('admission_payment', args=[applicant.temp_reg_number]))
        self.assertContains(response, 'Payment Instructions')
        thread.assert_called_once()
        thread.return_value.start.assert_called_once_with()
        self.assertEqual(post.call_count, 0)

        thread.call_args.kwargs['target'](*thread.call_args.kwargs['args'])
        self.assertEqual(post.call_count, 1)
        self.assertTrue(Applicant.objects.filter(pk=applicant.pk).exists())

    def test_admission_form_skips_redundant_native_validation_before_final_request(self):
        registrar_client, _ = self._make_admission_client()
        response = registrar_client.get(reverse('apply_admission'))

        self.assertContains(response, 'form.noValidate = true;')
        self.assertNotContains(response, 'Dispatching confirmation email...')

    @patch('portal.views._applicant_email')
    def test_admission_payment_verified_and_approval_emails_fire_once(self, send_applicant_email):
        from django.test import Client
        from portal.models import AdmissionCampaign
        from portal.views import provision_admission_accounts

        client, (campaign, classroom) = self._make_admission_client()
        registrar = get_user_model().objects.create_user(username='admission-email-registrar', is_staff=True)
        AccountProfile.objects.create(user=registrar, role='admin')
        client.force_login(registrar)
        applicant = Applicant.objects.create(
            campaign=campaign, first_name='Ada', last_name='Lovelace', other_name='Byron',
            intended_class=classroom, parent_name='Grace Lovelace', parent_phone='08012345678',
            parent_email='parent@example.com', father_name='Grace Lovelace', father_phone='08012345678',
            father_email='parent@example.com', father_address='One Main Street',
            state_of_origin='Lagos', lga='Ikeja', sex='Female', date_of_birth='2018-04-12',
        )
        for _ in range(2):
            client.post(reverse('review_applicants'), {'action': 'verify_payment', 'applicant_id': applicant.pk})
        applicant.refresh_from_db()
        self.assertEqual(send_applicant_email.call_count, 1)
        self.assertEqual(applicant.payment_status, 'Verified')

        for _ in range(2):
            client.post(reverse('review_applicants'), {'action': 'approve_enroll', 'applicant_id': applicant.pk})
        applicant.refresh_from_db()
        self.assertEqual(applicant.admission_status, 'Approved')
        self.assertEqual(send_applicant_email.call_count, 2)

    @patch.dict(os.environ, {'RESEND_API_KEY': 'test-resend-key'})
    @patch('portal.views.send_branded_email')
    def test_admission_acceptance_email_runs_after_commit_without_passwords(self, send_email):
        from django.test import Client
        client, (campaign, classroom) = self._make_admission_client()
        applicant = Applicant.objects.create(
            campaign=campaign, first_name='Ada', last_name='Lovelace', other_name='Byron',
            intended_class=classroom, parent_name='Grace Lovelace', parent_phone='08012345678',
            parent_email='parent@example.com', father_name='Grace Lovelace', father_phone='08012345678',
            father_email='parent@example.com', father_address='One Main Street',
            state_of_origin='Lagos', lga='Ikeja', sex='Female', date_of_birth='2018-04-12',
            admission_status='Approved',
        )

        with self.captureOnCommitCallbacks(execute=True):
            response = client.post(reverse('admission_complete_profile'), {
                'temp_reg_number': applicant.temp_reg_number,
                'parent_choice': 'father',
                'guardian_name': 'Grace Lovelace',
                'guardian_phone': '08012345678',
                'guardian_email': 'parent@example.com',
                'guardian_address': 'One Main Street',
                'state_of_origin': 'Lagos',
                'lga': 'Ikeja',
            })

        self.assertEqual(response.status_code, 200, response.content.decode())
        self.assertEqual(Applicant.objects.get(pk=applicant.pk).admission_status, 'Accepted')
        self.assertEqual(send_email.call_count, 1)
        self.assertFalse(any('password' in key.lower() for key in send_email.call_args.kwargs))

    @patch.dict(os.environ, {'RESEND_API_KEY': 'test-resend-key'})
    @patch('portal.utils.requests.post')
    def test_payroll_disbursement_emails_net_pay_once(self, post):
        from portal.models import StaffSalaryProfile, PayrollRun, Payslip
        from django.test import Client

        post.return_value.raise_for_status.return_value = None
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        staff = get_user_model().objects.create_user(username='payroll-email-staff', email='staff@example.com')
        bursar = get_user_model().objects.create_user(username='payroll-email-bursar', is_staff=True)
        AccountProfile.objects.create(user=bursar, role='admin')
        profile = StaffSalaryProfile.objects.create(user=staff, academic_session=session, academic_term=term)
        run = PayrollRun.objects.create(month=1, year=2026, academic_session=session, academic_term=term, status='Approved')
        Payslip.objects.create(salary_profile=profile, payroll_run=run, gross_pay=100000, total_deductions=10000, net_pay=90000)
        client = Client()
        client.force_login(bursar)

        for _ in range(2):
            client.post(reverse('run_payroll'), {'action': 'disburse_run', 'run_id': run.pk, 'month': '1', 'year': '2026'})

        self.assertEqual(post.call_count, 1)
        self.assertIn('NGN 90,000.00', post.call_args.kwargs['json']['html'])

    @patch.dict(os.environ, {'RESEND_API_KEY': 'test-resend-key'})
    @patch('portal.utils.send_push_notification_to_user')
    @patch('portal.views.send_branded_email')
    def test_internal_message_sends_push_and_email_and_skips_no_email_users(self, send_email, send_push):
        send_push.return_value = (1, 0)
        sender = get_user_model().objects.create_user(username='message-sender')
        recipient = get_user_model().objects.create_user(username='message-recipient', email='parent@example.com')
        no_email = get_user_model().objects.create_user(username='message-no-email')

        from portal.views import _send_message
        _send_message(sender, 'School update', 'Please read this update.', 'Important', [recipient, no_email])

        self.assertEqual(send_email.call_count, 1)
        self.assertEqual(send_email.call_args.kwargs['recipient'], 'parent@example.com')
        self.assertEqual(send_push.call_count, 2)
        self.assertEqual(MessageRecipient.objects.filter(recipient_user__in=[recipient, no_email]).count(), 2)

    @patch.dict(os.environ, {'RESEND_API_KEY': 'test-resend-key'})
    @patch('portal.utils.send_push_notification_to_user')
    @patch('portal.views.send_branded_email')
    def test_internal_message_uses_teacher_profile_email_when_user_email_is_blank(self, send_email, send_push):
        send_push.return_value = (1, 0)
        sender = get_user_model().objects.create_user(username='message-sender-2')
        staff_user = get_user_model().objects.create_user(username='staff-user-no-login-email', email='')
        Teacher.objects.create(
            first_name='Tayo',
            last_name='Teacher',
            phone_number='08070001122',
            email='teacher-record@example.com',
            user=staff_user,
        )
        AccountProfile.objects.create(user=staff_user, role='teacher')

        from portal.views import _send_message
        _send_message(sender, 'Staff update', 'Please attend briefing.', 'Important', [staff_user])

        self.assertEqual(send_email.call_count, 1)
        self.assertEqual(send_email.call_args.kwargs['recipient'], 'teacher-record@example.com')
        self.assertEqual(send_push.call_count, 1)

    @patch.dict(os.environ, {'RESEND_API_KEY': 'test-resend-key'})
    @patch('portal.utils.requests.post', side_effect=__import__('requests').RequestException('offline'))
    def test_fee_payment_is_saved_when_receipt_email_fails(self, _post):
        self._make_bursary_setup()
        from portal.models import FeeStructure, FeeStructureItem, StudentFeeAccount

        classroom = ClassRoom.objects.get(name='Primary 4')
        term = AcademicTerm.objects.get(term_name='First Term')
        student = Student.objects.get(first_name='FeeTest')
        structure = FeeStructure.objects.create(classroom=classroom, term=term, session=term.session)
        fee_item = FeeStructureItem.objects.create(fee_structure=structure, description='Tuition', amount=5000)
        account, _ = StudentFeeAccount.objects.get_or_create(
            student=student, term=term, session=term.session, defaults={'total_billed': 5000},
        )
        bursar = get_user_model().objects.create_user(username='fee-email-bursar', is_staff=True)
        AccountProfile.objects.create(user=bursar, role='admin')
        self.client.force_login(bursar)

        response = self.client.post(reverse('bursary_dashboard'), {
            'action': 'record_payment', 'account_id': account.pk,
            'fee_item_id': fee_item.pk, 'amount_paid': '1500',
        })

        self.assertEqual(response.status_code, 302)
        self.assertEqual(FeePayment.objects.filter(account=account).count(), 1)

    @patch('portal.views.send_branded_email')
    def test_successful_fee_receipt_contains_reference_and_remaining_item_balance(self, send_email):
        self._make_bursary_setup()
        from portal.models import FeeStructure, FeeStructureItem, StudentFeeAccount

        classroom = ClassRoom.objects.get(name='Primary 4')
        term = AcademicTerm.objects.get(term_name='First Term')
        student = Student.objects.get(first_name='FeeTest')
        structure = FeeStructure.objects.create(classroom=classroom, term=term, session=term.session)
        fee_item = FeeStructureItem.objects.create(fee_structure=structure, description='Tuition', amount=5000)
        account = StudentFeeAccount.objects.get(student=student, term=term, session=term.session)
        bursar = get_user_model().objects.create_user(username='fee-receipt-bursar', is_staff=True)
        AccountProfile.objects.create(user=bursar, role='admin')
        self.client.force_login(bursar)

        self.client.post(reverse('bursary_dashboard'), {
            'action': 'record_payment', 'account_id': account.pk,
            'fee_item_id': fee_item.pk, 'amount_paid': '1500',
        })

        email_details = send_email.call_args.kwargs['details']
        self.assertEqual(email_details['Amount received'], 'NGN 1,500.00')
        self.assertEqual(email_details['Receipt reference(s)'], f'FP-{FeePayment.objects.get(account=account).pk}')
        self.assertEqual(email_details['Remaining Tuition balance'], 'NGN 3,500.00')

    @patch.dict(os.environ, {'RESEND_API_KEY': 'test-resend-key'})
    @patch('portal.utils.send_push_notification_to_user')
    @patch('portal.views.send_branded_email')
    def test_weekly_fee_reminder_creates_inbox_message_email_and_skips_duplicates(self, send_email, send_push):
        send_push.return_value = (1, 0)
        self._make_bursary_setup()
        from django.core.management import call_command
        from portal.models import StudentFeeAccount

        student = Student.objects.get(first_name='FeeTest')
        account = StudentFeeAccount.objects.create(
            student=student, term=AcademicTerm.objects.get(term_name='First Term'),
            session=AcademicSession.objects.get(name='2026/2027'), total_billed=4000, amount_paid=1000,
        )
        account.total_billed = 4000
        account.amount_paid = 1000
        account.save()

        call_command('send_weekly_fee_reminders', stdout=io.StringIO())
        call_command('send_weekly_fee_reminders', stdout=io.StringIO())

        self.assertEqual(send_email.call_count, 1)
        self.assertEqual(send_push.call_count, 1)
        recipient = MessageRecipient.objects.get(recipient_user=student.parent.user)
        self.assertEqual(recipient.message.subject, 'Weekly outstanding fee reminder')
        self.assertIn('FeeTest Student', recipient.message.body)
        self.assertIn('NGN 3,000.00', recipient.message.body)

    def _make_bursary_setup(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        parent_user = get_user_model().objects.create_user(username='fee-email-parent', email='parent@example.com')
        parent = Parent.objects.create(
            first_name='Fee', last_name='Parent', phone_number='08055550111', sex='Female',
            marital_status='Married', address='Address', state='Lagos', lga='Ikeja',
            email='parent@example.com', user=parent_user,
        )
        Student.objects.create(
            first_name='FeeTest', last_name='Student', sex='Female', date_of_birth='2015-01-01',
            state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)',
            current_class=classroom, parent=parent,
        )

    def _make_admission_client(self):
        from django.test import Client
        from portal.models import AcademicSession, AcademicTerm, AdmissionCampaign, ClassRoom

        session = AcademicSession.objects.create(name='2026/2027')
        term = AcademicTerm.objects.create(session=session, term_name='First Term')
        campaign = AdmissionCampaign.objects.create(
            campaign_name='Email Test', target_session=session, target_term=term,
            deadline=timezone.now() + datetime.timedelta(days=10), status='Active', application_fee=2500,
        )
        classroom = ClassRoom.objects.create(name='Primary 1', section='Primary', level_number=1)
        client = Client()
        return client, (campaign, classroom)

    @staticmethod
    def _application_form_data():
        from portal.models import ClassRoom
        classroom = ClassRoom.objects.get(name='Primary 1')
        return {
            'first_name': 'Ada', 'last_name': 'Lovelace', 'other_name': 'Byron',
            'date_of_birth': '2018-04-12', 'sex': 'Female', 'state_of_origin': 'Lagos',
            'lga': 'Ikeja', 'programme_of_study': 'Primary (PRY)',
            'intended_class': str(classroom.pk), 'father_name': 'Grace Lovelace',
            'father_phone': '08012345678', 'father_email': 'parent@example.com',
            'father_address': 'One Main Street', 'parent_email': 'parent@example.com',
        }


class AdmissionCampaignArchiveLoginTests(TestCase):
    def test_archived_campaign_is_not_shown_on_login(self):
        session = AcademicSession.objects.create(name='2026/2027')
        term = AcademicTerm.objects.create(session=session, term_name='First Term')
        campaign = AdmissionCampaign.objects.create(
            campaign_name='Archived Admissions',
            target_session=session,
            target_term=term,
            deadline=timezone.now() + datetime.timedelta(days=10),
            status='Active',
        )

        campaign.status = 'Archived'
        campaign.save()

        response = self.client.get(reverse('login'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Welcome Back')
        self.assertNotContains(response, campaign.campaign_name)
        self.assertNotContains(response, 'admission-banner')

    def test_archiving_expired_campaign_removes_login_card(self):
        user = get_user_model().objects.create_user(
            username='campaign-registrar', password='pass123',
        )
        AccountProfile.objects.create(user=user, role='registrar')
        self.client.force_login(user)
        session = AcademicSession.objects.create(name='2026/2027')
        term = AcademicTerm.objects.create(session=session, term_name='First Term')
        campaign = AdmissionCampaign.objects.create(
            campaign_name='Archived Campaign',
            target_session=session,
            target_term=term,
            deadline=timezone.now() + datetime.timedelta(days=5),
            status='Active',
        )

        response = self.client.post(reverse('manage_campaigns'), {
            'action': 'edit_campaign',
            'campaign_id': campaign.pk,
            'campaign_name': campaign.campaign_name,
            'target_session': session.pk,
            'target_term': term.pk,
            'application_fee': '2500',
            'deadline_date': (timezone.localdate() - datetime.timedelta(days=1)).isoformat(),
            'deadline_time': '23:59',
            'status': 'Archived',
        })

        self.assertRedirects(response, reverse('manage_campaigns'))
        campaign.refresh_from_db()
        self.assertEqual(campaign.status, 'Archived')
        self.assertFalse(campaign.is_active)

        self.client.logout()
        response = self.client.get(reverse('login'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Welcome Back')
        self.assertNotContains(response, campaign.campaign_name)
        self.assertNotContains(response, 'admission-banner')


class AdmissionApprovalWorkflowTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='registrar', password='pass123')
        AccountProfile.objects.create(user=self.user, role='registrar')
        self.client.force_login(self.user)
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term')
        campaign = AdmissionCampaign.objects.create(
            campaign_name='2026 Admissions',
            target_session=session,
            target_term=term,
            deadline=timezone.now() + datetime.timedelta(days=30),
        )
        classroom = ClassRoom.objects.create(name='Primary 1', section='Primary', level_number=1)
        self.applicant = Applicant.objects.create(
            campaign=campaign,
            first_name='Ada',
            last_name='Lovelace',
            sex='Female',
            date_of_birth=datetime.date(2018, 4, 12),
            state_of_origin='Lagos',
            lga='Ikeja',
            intended_class=classroom,
            parent_name='Grace Lovelace',
            parent_phone='08012345678',
            parent_email='grace@example.com',
            payment_status='Verified',
        )

    def test_application_number_is_structured_readable_and_unique(self):
        match = re.fullmatch(r'FLA-26-PRIMARY1-([A-HJ-KM-NP-Z2-9]{6})', self.applicant.temp_reg_number)
        self.assertIsNotNone(match)
        self.assertNotRegex(match.group(1), r'[ILO01]')

        second_applicant = Applicant.objects.create(
            campaign=self.applicant.campaign,
            first_name='Grace',
            last_name='Hopper',
            intended_class=self.applicant.intended_class,
        )
        self.assertNotEqual(self.applicant.temp_reg_number, second_applicant.temp_reg_number)

    @patch('portal.utils.send_branded_email', return_value=True)
    def test_registration_email_uses_branded_resend_sender(self, send_email):
        self.assertTrue(send_registration_email(self.applicant))
        self.assertEqual(send_email.call_args.kwargs['recipient'], self.applicant.parent_email)
        self.assertIn(self.applicant.temp_reg_number, send_email.call_args.kwargs['subject'])

    def test_approval_creates_and_links_parent_profile(self):
        response = self.client.post(reverse('review_applicants'), {
            'action': 'approve_enroll',
            'applicant_id': self.applicant.pk,
        })

        self.assertRedirects(response, reverse('review_applicants'))
        completion_response = self.client.post(reverse('admission_complete_profile'), {
            'temp_reg_number': self.applicant.temp_reg_number,
            'parent_choice': 'father',
            'guardian_name': 'Grace Lovelace',
            'guardian_phone': '08012345678',
            'guardian_email': 'grace@example.com',
            'guardian_address': 'One Main Street',
            'state_of_origin': 'Lagos',
            'lga': 'Ikeja',
        })
        applicant = Applicant.objects.get(pk=self.applicant.pk)
        parent = applicant.provisioned_parent
        student = applicant.enrolled_student
        self.assertIsNotNone(parent)
        self.assertIsNotNone(student)
        self.assertEqual(student.parent, parent)
        self.assertEqual(parent.first_name, 'Grace')
        self.assertEqual(parent.last_name, 'Lovelace')
        self.assertTrue(parent.user.check_password('lovelace'))
        self.assertIsNotNone(authenticate(username=parent.phone_number, password='lovelace'))
        self.assertIsNotNone(authenticate(username=parent.parent_id, password='lovelace'))
        self.assertEqual(applicant.student_id, student.student_id)
        self.assertEqual(applicant.parent_id, parent.parent_id)
        self.assertRegex(parent.parent_id, r'^FLA/PAR/2026/\d{3}$')
        self.assertEqual(completion_response.json()['credentials'][0]['portal_url'], 'https://flpa.sch.ng/login/')

    def test_revoke_deletes_generated_profiles_and_returns_to_verified(self):
        self.client.post(reverse('review_applicants'), {
            'action': 'approve_enroll',
            'applicant_id': self.applicant.pk,
        })
        applicant = Applicant.objects.get(pk=self.applicant.pk)
        student_id = applicant.enrolled_student_id
        parent_id = applicant.provisioned_parent_id

        response = self.client.post(reverse('revoke_admission', args=[applicant.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['success'])
        applicant.refresh_from_db()
        self.assertEqual(applicant.admission_status, 'Verified')
        self.assertIsNone(applicant.enrolled_student)
        self.assertIsNone(applicant.provisioned_parent)
        self.assertEqual(applicant.student_id, '')
        self.assertEqual(applicant.parent_id, '')
        self.assertFalse(Student.objects.filter(pk=student_id).exists())
        self.assertFalse(Parent.objects.filter(pk=parent_id).exists())

    @patch('portal.views._queue_applicant_email')
    def test_revoke_approved_admission_queues_one_branded_status_email(self, queue_email):
        self.client.post(reverse('review_applicants'), {
            'action': 'approve_enroll',
            'applicant_id': self.applicant.pk,
        })
        self.applicant.refresh_from_db()
        self.assertEqual(self.applicant.admission_status, 'Approved')

        response = self.client.post(reverse('revoke_admission', args=[self.applicant.pk]))

        self.assertEqual(response.status_code, 200)
        self.applicant.refresh_from_db()
        self.assertEqual(self.applicant.admission_status, 'Verified')
        queue_email.assert_called_once()
        email_call = queue_email.call_args
        self.assertEqual(email_call.args[0], self.applicant)
        self.assertEqual(email_call.args[2], 'Admission approval has been revoked')
        self.assertEqual(email_call.args[4]['Admission status'], 'Approval revoked')
        self.assertEqual(email_call.args[4]['Previous status'], 'Approved')
        self.assertEqual(email_call.kwargs['action_label'], 'View application status')

        repeated_response = self.client.post(reverse('revoke_admission', args=[self.applicant.pk]))
        self.assertEqual(repeated_response.status_code, 404)
        queue_email.assert_called_once()

    @patch('portal.views.threading.Thread')
    def test_revoke_persists_when_revocation_email_fails(self, thread):
        self.client.post(reverse('review_applicants'), {
            'action': 'approve_enroll',
            'applicant_id': self.applicant.pk,
        })
        thread.return_value.start.side_effect = lambda: thread.call_args.kwargs['target'](
            *thread.call_args.kwargs['args']
        )

        with patch('portal.views.send_branded_email', side_effect=__import__('requests').RequestException('offline')):
            response = self.client.post(reverse('revoke_admission', args=[self.applicant.pk]))

        self.assertEqual(response.status_code, 200)
        self.applicant.refresh_from_db()
        self.assertEqual(self.applicant.admission_status, 'Verified')

    @patch('portal.views._queue_applicant_email')
    @patch('portal.views._applicant_email')
    def test_normal_rejection_does_not_queue_revocation_email(self, approval_email, queue_email):
        response = self.client.post(reverse('review_applicants'), {
            'action': 'reject',
            'applicant_id': self.applicant.pk,
        })

        self.assertEqual(response.status_code, 302)
        self.applicant.refresh_from_db()
        self.assertEqual(self.applicant.admission_status, 'Rejected')
        queue_email.assert_not_called()
        approval_email.assert_called_once()

    def test_approval_prompts_to_reuse_existing_parent_and_revoke_preserves_it(self):
        parent_user = get_user_model().objects.create_user(username='existing-parent', password='pass123')
        parent = Parent.objects.create(
            first_name='Grace', last_name='Lovelace', phone_number=self.applicant.parent_phone,
            sex='Female', marital_status='Married', address='One Main Street', state='Lagos', lga='Ikeja',
            user=parent_user,
        )
        response = self.client.post(reverse('review_applicants'), {
            'action': 'approve_enroll', 'applicant_id': self.applicant.pk,
        })
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Existing parent account found')

        self.client.post(reverse('review_applicants'), {
            'action': 'approve_enroll', 'applicant_id': self.applicant.pk,
            'confirm_parent_link': 'yes',
        })
        applicant = Applicant.objects.get(pk=self.applicant.pk)
        self.assertEqual(applicant.parent_profile, parent)
        self.assertTrue(applicant.parent_profile_is_existing)

        self.client.post(reverse('admission_complete_profile'), {
            'temp_reg_number': applicant.temp_reg_number,
            'parent_choice': 'father',
            'guardian_name': 'Grace Lovelace',
            'guardian_phone': self.applicant.parent_phone,
            'guardian_address': 'One Main Street',
            'state_of_origin': 'Lagos',
            'lga': 'Ikeja',
        })
        applicant.refresh_from_db()
        applicant.admission_status = 'Approved'
        applicant.save(update_fields=['admission_status'])
        response = self.client.post(reverse('revoke_admission', args=[applicant.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(Parent.objects.filter(pk=parent.pk).exists())

    def test_single_name_admission_parent_uses_first_name_as_initial_password(self):
        self.applicant.admission_status = 'Approved'
        self.applicant.parent_name = 'Grace'
        self.applicant.father_name = 'Grace'
        self.applicant.father_phone = '08087654321'
        self.applicant.father_address = 'One Main Street'
        self.applicant.save()

        student, parent = provision_admission_accounts(self.applicant, 'father')

        self.assertIsNotNone(student)
        self.assertEqual(parent.last_name, '')
        self.assertTrue(parent.user.check_password('grace'))


class ParentChildApplicationTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='parent-user', password='pass123')
        self.parent = Parent.objects.create(
            first_name='Grace', last_name='Lovelace', phone_number='08012345678', sex='Female',
            marital_status='Married', address='One Main Street', state='Lagos', lga='Ikeja', user=self.user,
        )
        AccountProfile.objects.create(user=self.user, role='parent')
        self.client.force_login(self.user)
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term')
        self.campaign = AdmissionCampaign.objects.create(
            campaign_name='2026 Admissions', target_session=session, target_term=term,
            deadline=timezone.now() + datetime.timedelta(days=30), status='Active',
        )
        self.classroom = ClassRoom.objects.create(name='Primary 1', section='Primary', level_number=1)

    def test_parent_can_apply_for_another_child_without_parent_fields(self):
        response = self.client.post(reverse('parent_child_application'), {
            'first_name': 'Ada', 'last_name': 'Lovelace', 'other_name': 'Byron',
            'date_of_birth': '2018-04-12', 'sex': 'Female', 'intended_class': self.classroom.pk,
            'state_of_origin': 'Lagos', 'lga': 'Ikeja', 'programme_of_study': 'Primary (PRY)',
        })
        self.assertRedirects(response, reverse('parent_dashboard'))
        applicant = Applicant.objects.get(first_name='Ada')
        self.assertEqual(applicant.parent_profile, self.parent)
        self.assertEqual(applicant.parent_phone, self.parent.phone_number)

    def test_parent_bursary_renders_without_fee_accounts(self):
        Student.objects.create(
            first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01',
            state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', parent=self.parent,
        )

        response = self.client.get(reverse('parent_bursary'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context['children']), 1)
        self.assertEqual(response.context['children'][0].fee_accounts_list, [])

    def test_parent_bursary_renders_existing_fee_accounts_without_balance_error(self):
        historical_term = AcademicTerm.objects.create(session=self.campaign.target_session, term_name='Second Term')
        student = Student.objects.create(
            first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01',
            state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', parent=self.parent,
        )
        StudentFeeAccount.objects.create(
            student=student, term=historical_term, session=self.campaign.target_session,
            total_billed=5000, amount_paid=1000,
        )

        response = self.client.get(reverse('parent_bursary'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(len(response.context['children']), 1)
        self.assertEqual(len(response.context['children'][0].fee_accounts_list), 1)


class PublicBatchApplicationTests(TestCase):
    def setUp(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term')
        self.campaign = AdmissionCampaign.objects.create(
            campaign_name='2026 Admissions', target_session=session, target_term=term,
            deadline=timezone.now() + datetime.timedelta(days=30), status='Active',
        )
        self.classroom = ClassRoom.objects.create(name='Primary 1', section='Primary', level_number=1)

    @patch('portal.views.send_branded_email')
    def test_public_batch_submission_creates_one_batch_and_two_applicants(self, send_email):
        response = self.client.post(reverse('batch_apply_admission'), {
            'parent_name': 'Grace Lovelace',
            'parent_phone': '08012345678',
            'parent_email': 'grace@example.com',
            'children-TOTAL_FORMS': '2',
            'children-INITIAL_FORMS': '0',
            'children-MIN_NUM_FORMS': '0',
            'children-MAX_NUM_FORMS': '1000',
            'children-0-first_name': 'Ada', 'children-0-last_name': 'Lovelace',
            'children-0-other_name': 'Byron', 'children-0-date_of_birth': '2018-04-12',
            'children-0-intended_class': self.classroom.pk,
            'children-1-first_name': 'Augusta', 'children-1-last_name': 'Lovelace',
            'children-1-other_name': 'Ada', 'children-1-date_of_birth': '2020-02-01',
            'children-1-intended_class': self.classroom.pk,
        })
        self.assertRedirects(response, reverse('login'))
        batch = AdmissionApplicationBatch.objects.get(parent_phone='08012345678')
        self.assertEqual(batch.applicants.count(), 2)
        self.assertEqual(batch.applicants.values_list('parent_phone', flat=True).distinct().count(), 1)
        self.assertEqual(send_email.call_count, 1)
        self.assertEqual(send_email.call_args.kwargs['recipient'], 'grace@example.com')
        self.assertIn('FLA-', send_email.call_args.kwargs['details']['Application numbers'])

    def test_admin_approving_batch_creates_one_parent_and_two_students(self):
        self.client.post(reverse('batch_apply_admission'), {
            'parent_name': 'Grace Lovelace', 'parent_phone': '08012345678', 'parent_email': 'grace@example.com',
            'children-TOTAL_FORMS': '2', 'children-INITIAL_FORMS': '0', 'children-MIN_NUM_FORMS': '0', 'children-MAX_NUM_FORMS': '1000',
            'children-0-first_name': 'Ada', 'children-0-last_name': 'Lovelace', 'children-0-other_name': 'Byron', 'children-0-date_of_birth': '2018-04-12', 'children-0-intended_class': self.classroom.pk,
            'children-1-first_name': 'Augusta', 'children-1-last_name': 'Lovelace', 'children-1-other_name': 'Ada', 'children-1-date_of_birth': '2020-02-01', 'children-1-intended_class': self.classroom.pk,
        })
        registrar = get_user_model().objects.create_user(username='batch-registrar', password='pass123')
        AccountProfile.objects.create(user=registrar, role='registrar')
        self.client.force_login(registrar)
        batch = AdmissionApplicationBatch.objects.get(parent_phone='08012345678')
        batch.applicants.update(payment_status='Verified')
        response = self.client.post(reverse('review_applicants'), {
            'action': 'approve_enroll', 'applicant_id': batch.applicants.first().pk,
        })
        self.assertRedirects(response, reverse('review_applicants'))
        parent = Parent.objects.get(phone_number='08012345678')
        self.assertEqual(Student.objects.filter(parent=parent).count(), 2)
        self.assertEqual(Parent.objects.filter(phone_number='08012345678').count(), 1)
        self.assertTrue(parent.user.check_password('lovelace'))

    def test_batch_one_word_parent_name_uses_first_name_as_password_seed(self):
        batch = AdmissionApplicationBatch.objects.create(
            campaign=self.campaign, parent_name='Grace', parent_phone='08087654321',
        )
        Applicant.objects.create(
            campaign=self.campaign, application_batch=batch, first_name='Ada', last_name='Student',
            sex='Female', date_of_birth=datetime.date(2018, 4, 12), intended_class=self.classroom,
        )

        parent, students = provision_batch_admission_accounts(batch)

        self.assertEqual(len(students), 1)
        self.assertEqual(parent.first_name, 'Grace')
        self.assertEqual(parent.last_name, '')
        self.assertTrue(parent.user.check_password('grace'))


class StudentRegistrationParentToggleTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='student-registrar', password='pass123', is_staff=True)
        AccountProfile.objects.create(user=self.user, role='registrar')
        self.client.force_login(self.user)
        self.classroom = ClassRoom.objects.create(name='Primary 1', section='Primary', level_number=1)

    def test_new_parent_state_and_lga_menus_open_above_fields_in_scrollable_modal(self):
        response = self.client.get(reverse('students'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, '#new-parent-fields .custom-select[data-name="parent_state"] .options-container,')
        self.assertContains(response, '#new-parent-fields .custom-select[data-name="parent_lga"] .options-container')
        self.assertContains(response, 'top: auto; bottom: 100%; margin-top: 0;')

    def student_data(self, **overrides):
        data = {
            'first_name': 'Ada',
            'last_name': 'Lovelace',
            'sex': 'Female',
            'date_of_birth': '2015-01-01',
            'state_of_origin': 'Lagos',
            'lga_of_origin': 'Ikeja',
            'program': 'Primary (PRY)',
            'current_class': self.classroom.name,
        }
        data.update(overrides)
        return data

    def test_student_can_be_registered_without_parent_details(self):
        response = self.client.post(reverse('students'), self.student_data(
            phone_number='08000000000', email='student@example.com',
        ))

        self.assertRedirects(response, reverse('students'))
        student = Student.objects.get(first_name='Ada', last_name='Lovelace')
        self.assertIsNone(student.parent)
        self.assertIsNone(student.phone_number)
        self.assertIsNone(student.email)
        self.assertFalse(Parent.objects.exists())

    def test_enabled_parent_link_requires_all_parent_fields(self):
        response = self.client.post(reverse('students'), self.student_data(
            link_parent='on', parent_first_name='Grace',
        ), follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'parent-link-error-summary')
        self.assertContains(response, 'parent_phone_number')
        self.assertEqual(response.context['parent_link_form_state']['values']['parent_first_name'], 'Grace')
        self.assertIn('Complete the highlighted details', response.context['parent_link_form_state']['summary'])
        self.assertEqual(response.context['parent_link_form_state']['errors']['parent_last_name'], 'This field is required.')
        self.assertFalse(Student.objects.filter(first_name='Ada', last_name='Lovelace').exists())
        self.assertFalse(Parent.objects.exists())

    def test_duplicate_parent_phone_highlights_phone_and_preserves_values(self):
        existing_parent = Parent.objects.create(
            first_name='Grace', last_name='Lovelace', phone_number='08012345678', sex='Female',
            marital_status='Married', address='One Main Street', state='Lagos', lga='Ikeja',
        )

        response = self.client.post(reverse('students'), self.student_data(
            parent_mode='new', parent_first_name='New', parent_last_name='Guardian',
            parent_phone_number=existing_parent.phone_number, parent_sex='Female',
            parent_marital_status='Married', parent_address='New Street',
            parent_state='Lagos', parent_lga='Ikeja',
        ), follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'This phone number is already linked to a parent.')
        self.assertEqual(response.context['parent_link_form_state']['errors']['parent_phone_number'], 'This phone number is already linked to a parent. Select that parent instead.')
        self.assertEqual(response.context['parent_link_form_state']['values']['parent_first_name'], 'New')
        self.assertFalse(Student.objects.filter(first_name='Ada', last_name='Lovelace').exists())

    def test_existing_parent_missing_selection_reopens_and_highlights_selector(self):
        response = self.client.post(reverse('students'), self.student_data(parent_mode='existing'), follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Select the existing parent you want to link.')
        self.assertEqual(response.context['parent_link_form_state']['errors']['existing_parent'], 'Select an existing parent from the list.')

    def test_enabled_parent_link_creates_and_links_parent(self):
        response = self.client.post(reverse('students'), self.student_data(
            link_parent='on', parent_first_name='Grace', parent_last_name='Lovelace',
            parent_phone_number='08012345678', parent_sex='Female',
            parent_marital_status='Married', parent_address='One Main Street',
            parent_state='Lagos', parent_lga='Ikeja',
        ))

        self.assertRedirects(response, reverse('students'))
        student = Student.objects.get(first_name='Ada', last_name='Lovelace')
        parent = Parent.objects.get(phone_number='08012345678')
        self.assertEqual(student.parent, parent)
        self.assertTrue(parent.user.check_password('lovelace'))

    def test_parents_manager_uses_new_parent_surname_as_initial_password(self):
        response = self.client.post(reverse('parents'), {
            'action': 'create_parent', 'first_name': 'Grace', 'last_name': 'Hopper',
            'phone_number': '08012345678', 'sex': 'Female', 'marital_status': 'Married',
            'address': 'Address', 'state': 'Lagos', 'lga': 'Ikeja',
        })

        self.assertRedirects(response, reverse('parents'))
        parent = Parent.objects.get(phone_number='08012345678')
        self.assertTrue(parent.user.check_password('hopper'))
        self.assertIsNotNone(authenticate(username=parent.phone_number, password='hopper'))
        self.assertIsNotNone(authenticate(username=parent.parent_id, password='hopper'))

    def test_create_new_parent_radio_creates_and_links_parent(self):
        response = self.client.post(reverse('students'), self.student_data(
            parent_mode='new', parent_first_name='Grace', parent_last_name='Lovelace',
            parent_phone_number='08012345678', parent_sex='Female',
            parent_marital_status='Married', parent_address='One Main Street',
            parent_state='Lagos', parent_lga='Ikeja',
        ))

        self.assertRedirects(response, reverse('students'))
        student = Student.objects.get(first_name='Ada', last_name='Lovelace')
        parent = Parent.objects.get(phone_number='08012345678')
        self.assertEqual(student.parent, parent)

    def test_existing_parent_can_be_selected_for_new_student(self):
        parent = Parent.objects.create(
            first_name='Grace', last_name='Lovelace', phone_number='08012345678', sex='Female',
            marital_status='Married', address='One Main Street', state='Lagos', lga='Ikeja',
        )

        response = self.client.post(reverse('students'), self.student_data(
            parent_mode='existing', existing_parent=parent.pk,
        ))

        self.assertRedirects(response, reverse('students'))
        student = Student.objects.get(first_name='Ada', last_name='Lovelace')
        self.assertEqual(student.parent, parent)
        self.assertEqual(Parent.objects.count(), 1)

    def test_existing_parent_selection_requires_a_parent(self):
        response = self.client.post(reverse('students'), self.student_data(parent_mode='existing'))

        self.assertRedirects(response, reverse('students'))
        self.assertFalse(Student.objects.filter(first_name='Ada', last_name='Lovelace').exists())


class ParentAccountProvisioningTests(TestCase):
    def setUp(self):
        self.parent = Parent.objects.create(
            first_name='Grace', last_name='Hopper', phone_number='08034561234', sex='Female',
            marital_status='Married', address='Address', state='Lagos', lga='Ikeja',
        )

    def test_shared_helper_sets_new_parent_surname_password_and_both_login_ids(self):
        create_portal_account(self.parent, 'parent', self.parent.last_name)
        self.parent.refresh_from_db()

        self.assertTrue(self.parent.user.check_password('hopper'))
        self.assertIsNotNone(authenticate(username=self.parent.phone_number, password='hopper'))
        self.assertIsNotNone(authenticate(username=self.parent.parent_id, password='hopper'))

    def test_reprovisioning_linked_parent_does_not_reset_custom_password(self):
        create_portal_account(self.parent, 'parent', self.parent.last_name)
        self.parent.user.set_password('KeepThisMixedCase9')
        self.parent.user.save(update_fields=['password'])

        create_portal_account(self.parent, 'parent', 'changed seed')
        self.parent.user.refresh_from_db()

        self.assertTrue(self.parent.user.check_password('KeepThisMixedCase9'))
        self.assertFalse(self.parent.user.check_password('hopper'))
        self.assertIsNotNone(authenticate(username=self.parent.parent_id, password='KeepThisMixedCase9'))

    def test_reprovisioning_existing_username_without_link_does_not_reset_password(self):
        user = get_user_model().objects.create_user(username=self.parent.parent_id, password='ExistingCustom9')

        create_portal_account(self.parent, 'parent', self.parent.last_name)
        self.parent.refresh_from_db()

        self.assertEqual(self.parent.user, user)
        self.assertTrue(user.check_password('ExistingCustom9'))
        self.assertFalse(user.check_password('hopper'))

    def test_backfill_uses_first_name_for_parent_without_surname(self):
        self.parent.last_name = ''
        self.parent.save(update_fields=['last_name'])
        call_command('backfill_accounts', stdout=io.StringIO())
        self.parent.refresh_from_db()

        self.assertTrue(self.parent.user.check_password('grace'))

    def test_backfill_does_not_reset_an_existing_username_password(self):
        user = get_user_model().objects.create_user(username=self.parent.parent_id, password='BackfillCustom9')

        call_command('backfill_accounts', stdout=io.StringIO())
        self.parent.refresh_from_db()

        self.assertEqual(self.parent.user, user)
        self.assertTrue(user.check_password('BackfillCustom9'))
        self.assertFalse(user.check_password('hopper'))

class SchoolPaymentBalanceTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='balance-parent', password='pass')
        self.parent = Parent.objects.create(
            first_name='Grace', last_name='Hopper', phone_number='08011112222', sex='Female',
            marital_status='Married', address='Address', state='Lagos', lga='Ikeja', user=self.user,
        )
        AccountProfile.objects.create(user=self.user, role='parent')
        self.client.force_login(self.user)
        self.session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        self.term = AcademicTerm.objects.create(session=self.session, term_name='First Term', is_active=True)
        self.classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        self.child_a = Student.objects.create(first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=self.classroom, parent=self.parent)
        self.child_b = Student.objects.create(first_name='Augusta', last_name='Lovelace', sex='Female', date_of_birth='2016-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=self.classroom, parent=self.parent)

    @patch('portal.views.send_branded_email')
    @patch('portal.utils.send_push_notification_to_user')
    def test_invoice_alert_does_not_appear_as_an_unread_inbox_message(self, send_push, send_email):
        send_push.return_value = (1, 0)
        from portal.views import generate_invoices_for_classroom

        classroom = ClassRoom.objects.create(name='Primary 5', section='Primary', level_number=5)
        student = Student.objects.create(
            first_name='Invoice', last_name='Student', sex='Female', date_of_birth='2016-01-01',
            state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)',
            current_class=classroom, parent=self.parent, status='Student',
        )
        structure = FeeStructure.objects.create(classroom=classroom, term=self.term, session=self.session)
        FeeStructureItem.objects.bulk_create([
            FeeStructureItem(fee_structure=structure, description='Tuition', amount=Decimal('40000'), is_compulsory=True),
        ])
        self.parent.email = 'parent@example.com'
        self.parent.save(update_fields=['email'])

        result = generate_invoices_for_classroom(self.term, self.session, classroom)
        response = self.client.get(reverse('inbox'))

        self.assertEqual(result['created'], 1)
        self.assertEqual(MessageRecipient.objects.filter(recipient_user=self.user).count(), 0)
        self.assertEqual(response.context['unread_inbox_count'], 0)
        self.assertEqual(response.context['unread_notification_count'], 1)
        self.assertFalse(Notification.objects.get(recipient=self.user).is_read)
        self.assertContains(response, 'Your inbox is empty.')
        send_email.assert_called_once()
        self.assertEqual(send_email.call_args.kwargs['recipient'], 'parent@example.com')
        send_push.assert_called_once()

    def test_creating_parent_payment_account_and_crediting(self):
        entry = credit_parent_balance(self.parent, Decimal('100000'), source='PAYSTACK_DVA', description='Test credit')
        account = ParentPaymentAccount.objects.get(parent=self.parent)
        self.assertEqual(account.balance, Decimal('100000'))
        self.assertEqual(entry.entry_type, 'CREDIT')

    def test_manual_school_account_transfer_cannot_credit_balance(self):
        with self.assertRaisesMessage(ValueError, 'only from a verified Paystack DVA deposit'):
            credit_parent_balance(self.parent, Decimal('100000'), source='MANUAL_BANK_TRANSFER')
        self.assertFalse(ParentPaymentAccount.objects.filter(parent=self.parent).exists())

    def test_manual_school_bank_transfer_cannot_fund_parent_balance(self):
        with self.assertRaisesMessage(ValueError, 'only from a verified Paystack DVA deposit'):
            credit_parent_balance(self.parent, Decimal('100000'), source='MANUAL_BANK_TRANSFER')
        self.assertFalse(ParentPaymentAccount.objects.filter(parent=self.parent).exists())

    def test_paying_one_child_charge_reduces_balance_correctly(self):
        credit_parent_balance(self.parent, Decimal('100000'), source='PAYSTACK_DVA')
        account = StudentFeeAccount.objects.create(student=self.child_a, term=self.term, session=self.session, total_billed=60000)
        pay_fee_account_balance_from_wallet(self.parent, self.user, account.pk, Decimal('50000'))
        payment_account = ParentPaymentAccount.objects.get(parent=self.parent)
        self.assertEqual(payment_account.balance, Decimal('50000'))
        account.refresh_from_db()
        self.assertEqual(account.amount_paid, Decimal('50000'))

    def test_paying_charge_for_another_child_uses_shared_balance(self):
        credit_parent_balance(self.parent, Decimal('100000'), source='PAYSTACK_DVA')
        account_a = StudentFeeAccount.objects.create(student=self.child_a, term=self.term, session=self.session, total_billed=60000)
        account_b = StudentFeeAccount.objects.create(student=self.child_b, term=self.term, session=self.session, total_billed=15000)
        pay_fee_account_balance_from_wallet(self.parent, self.user, account_a.pk, Decimal('60000'))
        pay_fee_account_balance_from_wallet(self.parent, self.user, account_b.pk, Decimal('15000'))
        payment_account = ParentPaymentAccount.objects.get(parent=self.parent)
        self.assertEqual(payment_account.balance, Decimal('25000'))

    def test_insufficient_balance_raises_and_does_not_debit(self):
        credit_parent_balance(self.parent, Decimal('10000'), source='PAYSTACK_DVA')
        account = StudentFeeAccount.objects.create(student=self.child_a, term=self.term, session=self.session, total_billed=60000)
        with self.assertRaises(InsufficientBalanceError):
            pay_fee_account_balance_from_wallet(self.parent, self.user, account.pk, Decimal('50000'))
        payment_account = ParentPaymentAccount.objects.get(parent=self.parent)
        self.assertEqual(payment_account.balance, Decimal('10000'))
        account.refresh_from_db()
        self.assertEqual(account.amount_paid, Decimal('0'))

    def test_duplicate_charge_payment_is_rejected(self):
        credit_parent_balance(self.parent, Decimal('100000'), source='PAYSTACK_DVA')
        account = StudentFeeAccount.objects.create(student=self.child_a, term=self.term, session=self.session, total_billed=60000)
        pay_fee_account_balance_from_wallet(self.parent, self.user, account.pk, Decimal('60000'))
        with self.assertRaises(ChargeAlreadySettledError):
            pay_fee_account_balance_from_wallet(self.parent, self.user, account.pk, Decimal('60000'))

    def test_duplicate_credit_reference_is_rejected(self):
        credit_parent_balance(self.parent, Decimal('5000'), source='PAYSTACK_DVA', reference='FIXED-REF-1')
        with self.assertRaises(DuplicateReferenceError):
            credit_parent_balance(self.parent, Decimal('5000'), source='PAYSTACK_DVA', reference='FIXED-REF-1')
        payment_account = ParentPaymentAccount.objects.get(parent=self.parent)
        self.assertEqual(payment_account.balance, Decimal('5000'))

    def test_result_locked_when_fees_outstanding(self):
        StudentFeeAccount.objects.create(student=self.child_a, term=self.term, session=self.session, total_billed=5000)
        status = student_result_access_status(self.child_a, self.term)
        self.assertFalse(status['fees_cleared'])
        self.assertFalse(status['access_granted'])

    def test_result_locked_when_fees_paid_but_access_fee_unpaid(self):
        StudentFeeAccount.objects.create(student=self.child_a, term=self.term, session=self.session, total_billed=5000, amount_paid=5000)
        status = student_result_access_status(self.child_a, self.term)
        self.assertTrue(status['fees_cleared'])
        self.assertFalse(status['access_granted'])
        self.assertFalse(status['result_access_fee'].is_paid)

    def test_result_unlocked_after_access_fee_paid(self):
        StudentFeeAccount.objects.create(student=self.child_a, term=self.term, session=self.session, total_billed=5000, amount_paid=5000)
        credit_parent_balance(self.parent, Decimal('200'), source='PAYSTACK_DVA')
        fee = get_or_create_result_access_fee(self.child_a, self.term)
        pay_result_access_fee_from_wallet(self.parent, self.user, fee.pk)
        status = student_result_access_status(self.child_a, self.term)
        self.assertTrue(status['access_granted'])

    def test_first_term_payment_does_not_unlock_second_term(self):
        second_term = AcademicTerm.objects.create(session=self.session, term_name='Second Term')
        StudentFeeAccount.objects.create(student=self.child_a, term=self.term, session=self.session, total_billed=5000, amount_paid=5000)
        credit_parent_balance(self.parent, Decimal('200'), source='PAYSTACK_DVA')
        fee = get_or_create_result_access_fee(self.child_a, self.term)
        pay_result_access_fee_from_wallet(self.parent, self.user, fee.pk)
        second_term_status = student_result_access_status(self.child_a, second_term)
        self.assertFalse(second_term_status['access_granted'])
        self.assertFalse(second_term_status['result_access_fee'].is_paid)

    def test_parent_with_multiple_children_shares_one_balance(self):
        credit_parent_balance(self.parent, Decimal('100000'), source='PAYSTACK_DVA')
        account_a = StudentFeeAccount.objects.create(student=self.child_a, term=self.term, session=self.session, total_billed=60000)
        account_b = StudentFeeAccount.objects.create(student=self.child_b, term=self.term, session=self.session, total_billed=15000)
        pay_fee_account_balance_from_wallet(self.parent, self.user, account_a.pk, Decimal('60000'))
        pay_fee_account_balance_from_wallet(self.parent, self.user, account_b.pk, Decimal('15000'))
        payment_account = ParentPaymentAccount.objects.get(parent=self.parent)
        self.assertEqual(payment_account.balance, Decimal('25000'))
        self.assertEqual(payment_account.ledger_entries.filter(entry_type='DEBIT').count(), 2)

    def test_parent_sees_balance_spends_part_and_balance_updates(self):
        credit_parent_balance(self.parent, Decimal('100000'), source='PAYSTACK_DVA')
        account = StudentFeeAccount.objects.create(student=self.child_a, term=self.term, session=self.session, total_billed=60000)
        self.assertContains(self.client.get(reverse('parent_payments')), '100,000.00')
        self.client.post(reverse('parent_pay_selected'), {
            'charge': [f'fee_account|{account.pk}'],
            f'amount::fee_account|{account.pk}': '30000',
        })
        self.assertEqual(ParentPaymentAccount.objects.get(parent=self.parent).balance, Decimal('70000'))
        self.assertContains(self.client.get(reverse('parent_payments')), '70,000.00')

    def test_bank_transfer_shows_correct_account_whatsapp_and_online_coming_soon(self):
        StudentFeeAccount.objects.create(student=self.child_a, term=self.term, session=self.session, total_billed=60000)

        response = self.client.get(reverse('parent_payments'))

        self.assertContains(response, 'Zenith Bank')
        self.assertContains(response, '1223688239')
        self.assertContains(response, 'Providus Bank')
        self.assertContains(response, '6507146199')
        self.assertContains(response, '07063747789')
        self.assertContains(response, 'https://wa.me/2347063747789')
        self.assertContains(response, 'Paystack funding — Coming Soon')
        self.assertContains(response, 'Dedicated Paystack account funding is not active yet.')
        self.assertContains(response, 'Pay from Balance')
        self.assertNotContains(response, 'paystack')

    def test_insufficient_balance_payment_is_rejected_with_message(self):
        account = StudentFeeAccount.objects.create(student=self.child_a, term=self.term, session=self.session, total_billed=80000)
        credit_parent_balance(self.parent, Decimal('1000'), source='PAYSTACK_DVA')

        response = self.client.post(reverse('parent_pay_selected'), {
            'charge': [f'fee_account|{account.pk}'],
            f'amount::fee_account|{account.pk}': '80000',
        }, follow=True)

        self.assertContains(response, 'Insufficient School Payment Balance')
        self.assertEqual(ParentPaymentAccount.objects.get(parent=self.parent).balance, Decimal('1000'))

    def test_pay_selected_pays_several_charges_for_different_children_at_once(self):
        credit_parent_balance(self.parent, Decimal('100000'), source='PAYSTACK_DVA')
        account_a = StudentFeeAccount.objects.create(student=self.child_a, term=self.term, session=self.session, total_billed=60000)
        account_b = StudentFeeAccount.objects.create(student=self.child_b, term=self.term, session=self.session, total_billed=15000)

        response = self.client.post(reverse('parent_pay_selected'), {
            'charge': [f'fee_account|{account_a.pk}', f'fee_account|{account_b.pk}'],
            f'amount::fee_account|{account_a.pk}': '60000', f'amount::fee_account|{account_b.pk}': '15000',
        }, follow=True)

        self.assertContains(response, 'Payment successful')
        self.assertEqual(ParentPaymentAccount.objects.get(parent=self.parent).balance, Decimal('25000'))
        self.assertEqual(ParentLedgerEntry.objects.filter(entry_type='DEBIT').count(), 2)

    def test_pay_selected_is_all_or_nothing_when_balance_is_short(self):
        credit_parent_balance(self.parent, Decimal('10000'), source='PAYSTACK_DVA')
        account_a = StudentFeeAccount.objects.create(student=self.child_a, term=self.term, session=self.session, total_billed=8000)
        account_b = StudentFeeAccount.objects.create(student=self.child_b, term=self.term, session=self.session, total_billed=8000)

        response = self.client.post(reverse('parent_pay_selected'), {
            'charge': [f'fee_account|{account_a.pk}', f'fee_account|{account_b.pk}'],
        }, follow=True)

        self.assertContains(response, 'Insufficient School Payment Balance')
        self.assertEqual(ParentPaymentAccount.objects.get(parent=self.parent).balance, Decimal('10000'))
        account_a.refresh_from_db()
        self.assertEqual(account_a.amount_paid, 0)

    def test_result_access_is_offered_only_after_results_are_out_and_fees_cleared(self):
        account = StudentFeeAccount.objects.create(student=self.child_a, term=self.term, session=self.session, total_billed=5000)

        def child_charge_types():
            return [c['charge_type'] for e in parent_payable_charges(self.parent) if e['child'] == self.child_a for c in e['charges']]

        self.assertNotIn('result_access', child_charge_types())
        self.term.reports_published = True
        self.term.save(update_fields=['reports_published'])
        self.assertNotIn('result_access', child_charge_types())
        account.amount_paid = 5000
        account.save()
        self.assertIn('result_access', child_charge_types())

    def test_fee_items_use_their_own_bank_account_choice(self):
        structure = FeeStructure.objects.create(classroom=self.classroom, term=self.term, session=self.session)
        FeeStructureItem.objects.create(fee_structure=structure, description='Excursion', amount=20000, is_compulsory=False)
        FeeStructureItem.objects.create(fee_structure=structure, description='Christmas', amount=5000, is_compulsory=False, payment_account='Contact School')

        charges = {c['label']: c['category'] for e in parent_payable_charges(self.parent) if e['child'] == self.child_a for c in e['charges']}

        self.assertEqual(charges['Excursion'], 'Other Payments')
        self.assertEqual(charges['Christmas'], 'Contact School')

    def test_excursion_amount_is_rounded_in_storage_backend_and_parent_ui(self):
        structure = FeeStructure.objects.create(classroom=self.classroom, term=self.term, session=self.session)
        item = FeeStructureItem.objects.create(
            fee_structure=structure, description='Excursion', amount=Decimal('19999.84'), is_compulsory=False,
        )
        item.refresh_from_db()

        self.assertEqual(item.amount, Decimal('20000.00'))
        charges = {
            charge['label']: charge['amount']
            for entry in parent_payable_charges(self.parent)
            if entry['child'] == self.child_a
            for charge in entry['charges']
        }
        self.assertEqual(charges['Excursion'], Decimal('20000.00'))

        response = self.client.get(reverse('parent_payments'))
        self.assertContains(response, '₦20,000')
        self.assertNotContains(response, '₦19,999.84')

    def test_payment_page_has_single_pay_button_and_no_per_charge_buttons(self):
        StudentFeeAccount.objects.create(student=self.child_a, term=self.term, session=self.session, total_billed=60000)

        response = self.client.get(reverse('parent_bursary'))

        self.assertContains(response, 'id="open-pay"')
        self.assertContains(response, 'Pay to Account')
        self.assertNotContains(response, 'How would you like to pay?</h2>')
        self.assertNotContains(response, 'class="pay-btn')

    @patch('portal.views._notify_users', side_effect=Exception('notification system down'))
    def test_notification_failure_does_not_reverse_successful_payment(self, mock_notify):
        credit_parent_balance(self.parent, Decimal('100000'), source='PAYSTACK_DVA')
        account = StudentFeeAccount.objects.create(student=self.child_a, term=self.term, session=self.session, total_billed=60000)

        response = self.client.post(reverse('parent_pay_selected'), {
            'charge': [f'fee_account|{account.pk}'],
            f'amount::fee_account|{account.pk}': '60000',
        })

        self.assertRedirects(response, reverse('parent_payments'))
        payment_account = ParentPaymentAccount.objects.get(parent=self.parent)
        self.assertEqual(payment_account.balance, Decimal('40000'))
        account.refresh_from_db()
        self.assertEqual(account.amount_paid, Decimal('60000'))


class DjangoCleanupImageTests(TestCase):
    def test_replacing_and_deleting_student_passport_removes_files(self):
        classroom = ClassRoom.objects.create(name='Primary 1', section='Primary', level_number=1)
        with tempfile.TemporaryDirectory() as media_root, self.settings(
            MEDIA_ROOT=media_root,
            STORAGES={
                'default': {'BACKEND': 'django.core.files.storage.FileSystemStorage'},
                'staticfiles': {'BACKEND': 'django.contrib.staticfiles.storage.StaticFilesStorage'},
            },
        ):
            student = Student.objects.create(
                first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01',
                state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)',
                current_class=classroom,
                passport=SimpleUploadedFile('old-passport.jpg', b'old-image', content_type='image/jpeg'),
            )
            old_path = student.passport.path
            self.assertTrue(os.path.exists(old_path))

            student.passport = SimpleUploadedFile('new-passport.jpg', b'new-image', content_type='image/jpeg')
            with self.captureOnCommitCallbacks(execute=True):
                student.save()
            new_path = student.passport.path

            self.assertFalse(os.path.exists(old_path))
            self.assertTrue(os.path.exists(new_path))

            with self.captureOnCommitCallbacks(execute=True):
                student.delete()
            self.assertFalse(os.path.exists(new_path))


class AcademicCalendarGuardTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(username='admin', password='adminpass123', is_staff=True)
        AccountProfile.objects.create(user=self.user, role='admin')
        self.client.force_login(self.user)

    def test_duplicate_session_creation_shows_error_message(self):
        AcademicSession.objects.create(name='2026/2027', is_active=True)

        response = self.client.post(
            reverse('academic_calendar'),
            {'action': 'create_session', 'name': '2026/2027'},
            follow=True,
        )

        self.assertContains(response, 'This Academic Session has already been created.')

    def test_audit_log_is_immutable_and_visible_to_superusers(self):
        superuser = get_user_model().objects.create_superuser(username='audit-superuser', password='pass', email='audit@example.com')
        audit_log = AuditLog.objects.create(
            user=superuser,
            action_type='RESULT_PUBLISHED',
            target_description='Primary 4 - First Term 2026/2027',
            ip_address='127.0.0.1',
            changes_json={'before': {'is_published': False}, 'after': {'is_published': True}},
        )
        self.client.force_login(superuser)

        response = self.client.get(reverse('admin_audit_logs'))

        self.assertContains(response, 'Primary 4 - First Term 2026/2027')
        audit_log.target_description = 'Altered'
        with self.assertRaises(ValueError):
            audit_log.save()

    def test_audit_log_dashboard_rejects_regular_staff(self):
        staff_user = get_user_model().objects.create_user(username='staff-user', password='pass', is_staff=True)
        self.client.force_login(staff_user)

        response = self.client.get(reverse('admin_audit_logs'))

        self.assertRedirects(response, f"{reverse('dashboard')}?next={reverse('admin_audit_logs')}")

    def test_admin_role_has_universal_role_decorator_access(self):
        admin_user = get_user_model().objects.create_user(username='role-admin', password='pass')
        AccountProfile.objects.create(user=admin_user, role='admin')
        self.client.force_login(admin_user)

        audit_response = self.client.get(reverse('admin_audit_logs'))
        results_response = self.client.get(reverse('results_process'))

        self.assertEqual(audit_response.status_code, 200)
        self.assertNotEqual(results_response.status_code, 302)

    def test_principal_mobile_nav_shows_bursary_class_ledger_instead_of_stats(self):
        principal_user = get_user_model().objects.create_user(username='principal-nav-user', password='pass')
        AccountProfile.objects.create(user=principal_user, role='principal')
        self.client.force_login(principal_user)

        response = self.client.get(reverse('dashboard'))

        self.assertContains(response, 'Bursary Class Ledger')
        self.assertContains(response, reverse('bursary_dashboard'))
        self.assertNotContains(response, '>Stats<')

    def test_admin_mobile_nav_orders_dashboard_ledgers_messages_and_more(self):
        response = self.client.get(reverse('dashboard'))

        self.assertContains(response, 'Student Ledgers')
        self.assertContains(response, reverse('bursary_dashboard'))
        self.assertContains(response, '>Messages<')
        self.assertNotContains(response, '>Stats<')

        nav = response.content.decode().split('<nav id="bottom-app-nav" class="bottom-app-nav', 1)[1].split('</nav>', 1)[0]
        labels = [
            nav.index('>Dashboard</span>'),
            nav.index('>Student Ledgers</span>'),
            nav.index('>Messages</span>'),
            nav.index('>More</span>'),
        ]
        self.assertEqual(labels, sorted(labels))

    def test_mobile_nav_is_rendered_without_hidden_utility(self):
        response = self.client.get(reverse('dashboard'))
        content = response.content.decode()
        nav_markup = content.split('<nav id="bottom-app-nav"', 1)[1].split('</nav>', 1)[0]
        nav_classes = nav_markup.split('class="', 1)[1].split('"', 1)[0].split()

        self.assertNotIn('hidden', nav_classes)

    def test_admin_sidebar_student_group_closes_before_staff_group(self):
        response = self.client.get(reverse('cbt_results'))
        content = response.content.decode()
        student_group = content.split('<!-- Student Manager (Collapsible) -->', 1)[1].split(
            '<!-- Staff Manager (Collapsible) -->', 1
        )[0]

        self.assertEqual(student_group.count('<div'), student_group.count('</div>'))

    def test_other_roles_mobile_nav_is_unchanged(self):
        teacher_user = get_user_model().objects.create_user(username='teacher-nav-user', password='pass')
        AccountProfile.objects.create(user=teacher_user, role='teacher')
        self.client.force_login(teacher_user)

        response = self.client.get(reverse('inbox'))

        self.assertNotContains(response, 'Bursary Class Ledger')
        self.assertNotContains(response, '>Stats<')

    def test_admin_user_roles_updates_profile_and_creates_audit_log(self):
        superuser = get_user_model().objects.create_superuser(username='role-superuser', password='pass', email='roles@example.com')
        target_user = get_user_model().objects.create_user(username='finance-user', password='pass')
        AccountProfile.objects.create(user=target_user, role='teacher')
        self.client.force_login(superuser)

        response = self.client.post(reverse('admin_user_roles'), {'user_id': target_user.pk, 'role': 'bursar'}, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(AccountProfile.objects.get(user=target_user).role, 'bursar')
        self.assertContains(response, 'Role updated for finance-user.')
        self.assertTrue(AuditLog.objects.filter(user=superuser, action_type='ROLE_CHANGED', target_description='finance-user').exists())

    def test_admin_user_roles_assigns_multiple_staff_roles(self):
        superuser = get_user_model().objects.create_superuser(username='multi-role-superuser', password='pass', email='multi@example.com')
        target_user = get_user_model().objects.create_user(username='multi-role-user', password='pass')
        AccountProfile.objects.create(user=target_user, role='teacher')
        self.client.force_login(superuser)

        response = self.client.post(reverse('admin_user_roles'), {'user_id': target_user.pk, 'roles': ['teacher', 'bursar']}, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertEqual(set(target_user.groups.values_list('name', flat=True)), {'Bursar', 'Teacher'})
        self.assertEqual(set(AuditLog.objects.get(user=superuser, action_type='ROLE_CHANGED').changes_json['after']['roles']), {'bursar', 'teacher'})

    def test_admin_user_roles_displays_only_staff_accounts(self):
        superuser = get_user_model().objects.create_superuser(username='roles-list-superuser', password='pass', email='roles-list@example.com')
        teacher_user = get_user_model().objects.create_user(username='teacher-user', password='pass')
        parent_user = get_user_model().objects.create_user(username='parent-user', password='pass')
        student_user = get_user_model().objects.create_user(username='student-user', password='pass')
        debug_user = get_user_model().objects.create_user(username='profile-debug-user', password='pass', is_staff=True)
        AccountProfile.objects.create(user=teacher_user, role='teacher')
        AccountProfile.objects.create(user=parent_user, role='parent')
        AccountProfile.objects.create(user=student_user, role='student')
        self.client.force_login(superuser)

        response = self.client.get(reverse('admin_user_roles'))

        self.assertContains(response, 'teacher-user')
        self.assertNotContains(response, 'parent-user')
        self.assertNotContains(response, 'student-user')
        self.assertNotContains(response, 'profile-debug-user')

    def test_result_processing_rejects_bursar_role(self):
        bursar_user = get_user_model().objects.create_user(username='bursar-user', password='pass')
        AccountProfile.objects.create(user=bursar_user, role='bursar')
        self.client.force_login(bursar_user)

        response = self.client.get(reverse('results_process'))

        self.assertRedirects(response, reverse('dashboard'))

    def test_report_card_context_uses_attendance_within_selected_term_dates(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True, reports_published=True)
        week = AcademicWeek.objects.create(term=term, week_number=1, start_date=datetime.date(2026, 9, 7), end_date=datetime.date(2026, 9, 11))
        classroom = ClassRoom.objects.create(name='Primary 1', section='Primary', level_number=1)
        student = Student.objects.create(first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom)
        register = AttendanceRegister.objects.create(classroom=classroom, session=session, date=week.start_date)
        Attendance.objects.create(register=register, student=student, classroom=classroom, session=session, date=week.start_date, status='Present')
        Attendance.objects.create(
            register=register, student=student, classroom=classroom, session=session,
            date=week.start_date, period='afternoon', status='Present',
        )

        response = self.client.get(reverse('report_card', args=[student.pk]), {'session': session.pk, 'term': term.pk})

        self.assertEqual(response.context['days_school_opened'], 10)
        self.assertEqual(response.context['days_present'], 2)

    def test_bursar_cannot_access_attendance_manager(self):
        bursar_user = get_user_model().objects.create_user(username='attendance-bursar', password='pass')
        AccountProfile.objects.create(user=bursar_user, role='bursar')
        self.client.force_login(bursar_user)

        response = self.client.get(reverse('attendance'))

        self.assertRedirects(response, reverse('dashboard'))

    def test_attendance_absences_raise_a_truancy_audit_event(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        week = AcademicWeek.objects.create(term=term, week_number=1, start_date=datetime.date(2026, 9, 7), end_date=datetime.date(2026, 9, 11))
        classroom = ClassRoom.objects.create(name='Primary 1', section='Primary', level_number=1)
        student = Student.objects.create(first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom)

        for day in range(3):
            self.client.post(reverse('attendance'), {
                'action': 'save_attendance', 'session': session.pk, 'term': term.pk,
                'classroom': classroom.pk, 'week': week.pk, 'day': day,
                f'status_{student.pk}': 'Absent',
            })

        student.refresh_from_db()
        self.assertTrue(student.consecutive_absence_flag)
        self.assertTrue(AuditLog.objects.filter(action_type='TRUANCY_FLAGGED', target_description=str(student)).exists())

    def test_admin_profile_edit_updates_user_details_and_picture(self):
        picture = SimpleUploadedFile('profile.gif', b'GIF87a', content_type='image/gif')

        response = self.client.post(reverse('admin_profile_edit'), {
            'first_name': 'Ada', 'last_name': 'Admin', 'email': 'ada@example.com', 'profile_picture': picture,
        }, follow=True)

        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, 'Ada')
        self.assertEqual(self.user.last_name, 'Admin')
        self.assertEqual(self.user.email, 'ada@example.com')
        self.assertTrue(self.user.account_profile.profile_picture.name)
        self.assertContains(response, 'Profile updated successfully.')

    def test_admin_profile_edit_ignores_empty_profile_picture_upload(self):
        response = self.client.post(reverse('admin_profile_edit'), {
            'first_name': 'Ada', 'last_name': 'Admin', 'email': 'ada@example.com',
            'profile_picture': SimpleUploadedFile('empty.jpg', b'', content_type='image/jpeg'),
        })

        self.assertRedirects(response, reverse('admin_profile_edit'))
        self.assertFalse(self.user.account_profile.profile_picture)

    def test_staff_class_allocation_bulk_save_updates_all_submitted_classrooms(self):
        first_teacher = Teacher.objects.create(first_name='Ada', last_name='Lovelace', staff_type='Teaching', phone_number='08000000000', email='ada@example.com')
        second_teacher = Teacher.objects.create(first_name='Grace', last_name='Hopper', staff_type='Teaching', phone_number='08000000001', email='grace@example.com')
        first_class = ClassRoom.objects.create(name='Primary 1', section='Primary', level_number=1, class_teacher=first_teacher)
        second_class = ClassRoom.objects.create(name='Primary 2', section='Primary', level_number=2)

        response = self.client.post(reverse('staff_class_allocation'), {
            f'teacher_{first_class.pk}': second_teacher.pk,
            f'teacher_{second_class.pk}': '',
        }, follow=True)

        first_class.refresh_from_db()
        second_class.refresh_from_db()
        self.assertEqual(first_class.class_teacher, second_teacher)
        self.assertIsNone(second_class.class_teacher)
        self.assertContains(response, 'All class teacher allocations updated successfully!')

    def test_calendar_terms_are_limited_to_the_active_session(self):
        active_session = AcademicSession.objects.create(name='2027/2028', is_active=True)
        inactive_session = AcademicSession.objects.create(name='2026/2027', is_active=False)
        active_term = AcademicTerm.objects.create(session=active_session, term_name='First Term')
        AcademicTerm.objects.create(session=inactive_session, term_name='Second Term')

        response = self.client.get(reverse('academic_calendar'))

        self.assertQuerySetEqual(response.context['terms'], [active_term])

    def test_active_academic_lists_exclude_graduated_and_inactive_students(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        active_student = Student.objects.create(first_name='Active', last_name='Student', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom, status='Active')
        graduated_student = Student.objects.create(first_name='Graduated', last_name='Student', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom, status='Graduated')
        inactive_student = Student.objects.create(first_name='Transferred', last_name='Student', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom, status='Transferred')
        SubjectResult.objects.create(student=active_student, term=term, subject=Subject.objects.create(name='Science'))
        SubjectResult.objects.create(student=graduated_student, term=term, subject=Subject.objects.get(name='Science'))
        SubjectResult.objects.create(student=inactive_student, term=term, subject=Subject.objects.get(name='Science'))
        TermEnrollment.objects.create(student=active_student, term=term, classroom=classroom)
        TermEnrollment.objects.create(student=graduated_student, term=term, classroom=classroom)
        TermEnrollment.objects.create(student=inactive_student, term=term, classroom=classroom)

        result_response = self.client.get(reverse('results_process'), {'session': session.pk, 'term': term.pk, 'classroom': classroom.pk})
        enrollment_response = self.client.get(reverse('term_enrollment'))
        allocation_response = self.client.get(reverse('student_class_allocation'))

        self.assertEqual([row['student'] for row in result_response.context['student_summaries']], [active_student])
        self.assertQuerySetEqual(enrollment_response.context['enrollments'], [TermEnrollment.objects.get(student=active_student, term=term)])
        self.assertQuerySetEqual(allocation_response.context['students'], [active_student])

    def test_historical_results_use_term_enrollment_classroom(self):
        historical_session = AcademicSession.objects.create(name='2025/2026')
        historical_term = AcademicTerm.objects.create(session=historical_session, term_name='Third Term', reports_published=True)
        active_session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        AcademicTerm.objects.create(session=active_session, term_name='First Term', is_active=True)
        historical_classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        current_classroom = ClassRoom.objects.create(name='Primary 5', section='Primary', level_number=5)
        student = Student.objects.create(first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=current_classroom)
        TermEnrollment.objects.create(student=student, term=historical_term, classroom=historical_classroom)
        SubjectResult.objects.create(student=student, term=historical_term, subject=Subject.objects.create(name='Mathematics'))

        response = self.client.get(reverse('results_process'), {'session': historical_session.pk, 'term': historical_term.pk, 'classroom': historical_classroom.pk})

        self.assertEqual([row['student'] for row in response.context['student_summaries']], [student])

        user = get_user_model().objects.create_user(username='historical-report-student', password='pass')
        student.user = user
        student.save(update_fields=['user'])
        AccountProfile.objects.create(user=user, role='student')
        self.client.force_login(user)
        ResultAccessFee.objects.create(student=student, term=historical_term, session=historical_session, amount=200, is_paid=True)

        response = self.client.get(reverse('student_report_hub'), {'session': historical_session.pk, 'term': historical_term.pk})

        self.assertContains(response, 'View Report Card')

    def test_historical_result_views_fall_back_to_stored_scores_without_enrollments(self):
        historical_session = AcademicSession.objects.create(name='2025/2026')
        historical_term = AcademicTerm.objects.create(session=historical_session, term_name='Third Term')
        active_session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        AcademicTerm.objects.create(session=active_session, term_name='First Term', is_active=True)
        historical_classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        current_classroom = ClassRoom.objects.create(name='Primary 5', section='Primary', level_number=5)
        subject = Subject.objects.create(name='Mathematics')
        unscored_subject = Subject.objects.create(name='English')
        ClassRoomSubject.objects.create(class_room=historical_classroom, subject=subject)
        ClassRoomSubject.objects.create(class_room=historical_classroom, subject=unscored_subject)
        student = Student.objects.create(first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=current_classroom)
        SubjectResult.objects.create(student=student, term=historical_term, subject=subject)
        query = {'session': historical_session.pk, 'term': historical_term.pk, 'classroom': historical_classroom.pk}

        process_response = self.client.get(reverse('results_process'), query)
        upload_response = self.client.get(reverse('results_uploads'), query)
        broadsheet_response = self.client.get(reverse('broadsheet'), query)

        self.assertEqual([row['student'] for row in process_response.context['student_summaries']], [student])
        self.assertQuerySetEqual(upload_response.context['students'], [student])
        self.assertContains(upload_response, '<script data-portal-script-scope>')
        self.assertEqual([row['student'] for row in broadsheet_response.context['rows']], [student])
        self.assertEqual(upload_response.context['results'][student.pk][unscored_subject.pk].total, 0)

    def test_teacher_student_directory_excludes_graduated_students(self):
        teacher = Teacher.objects.create(first_name='Ada', last_name='Lovelace', staff_type='Teaching', phone_number='08000000000', email='teacher@example.com')
        classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4, class_teacher=teacher)
        active_student = Student.objects.create(first_name='Active', last_name='Student', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom, status='Student')
        graduated_student = Student.objects.create(first_name='Graduated', last_name='Student', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom, status='Graduated')
        user = get_user_model().objects.create_user(username='directory-teacher', password='pass')
        teacher.user = user
        teacher.save(update_fields=['user'])
        AccountProfile.objects.create(user=user, role='teacher')
        self.client.force_login(user)

        response = self.client.get(reverse('students'))

        self.assertQuerySetEqual(response.context['students'], [active_student])

    def test_calendar_shows_empty_state_for_active_session_without_terms(self):
        AcademicSession.objects.create(name='2027/2028', is_active=True)

        response = self.client.get(reverse('academic_calendar'))

        self.assertContains(response, "No terms created for 2027/2028 yet. Click 'Create Term' to set them up.")

    def test_term_enrollment_synchronizes_existing_enrollment_to_current_class(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        previous_class = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        promoted_class = ClassRoom.objects.create(name='Primary 6', section='Primary', level_number=6)
        student = Student.objects.create(
            first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01',
            state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)',
            current_class=previous_class, status='Active',
        )
        enrollment = TermEnrollment.objects.create(student=student, term=term, classroom=previous_class)
        student.current_class = promoted_class
        student.save(update_fields=['current_class'])

        response = self.client.post(reverse('term_enrollment'), follow=True)

        enrollment.refresh_from_db()
        self.assertEqual(enrollment.classroom, promoted_class)
        self.assertContains(response, '1 enrollment(s) synchronized')

    def test_parent_manager_creates_and_links_parent_to_student(self):
        classroom = ClassRoom.objects.create(name='Primary 1', section='Primary', level_number=1)
        student = Student.objects.create(
            first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01',
            state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom,
        )
        response = self.client.post(reverse('parents'), {
            'action': 'create_parent', 'name': 'Grace Lovelace', 'phone_number': '08000000000',
            'sex': 'Female', 'email': '', 'religion': 'Christianity', 'occupation': 'Engineer',
            'marital_status': 'Married', 'address': 'One Main Street', 'state': 'Lagos', 'lga': 'Ikeja',
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        parent = Parent.objects.get(name='Grace Lovelace')
        self.client.post(reverse('parents'), {'action': 'link_student', 'parent': parent.pk, 'student': student.pk})
        student.refresh_from_db()
        self.assertEqual(student.parent, parent)

    def test_total_parents_metric_counts_only_parents_with_linked_students(self):
        classroom = ClassRoom.objects.create(name='Primary 1', section='Primary', level_number=1)
        student = Student.objects.create(
            first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01',
            state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom,
        )
        empty_nest_parent = Parent.objects.create(
            first_name='Grace', last_name='Empty', phone_number='08011110000', sex='Female',
            marital_status='Married', address='One Main Street', state='Lagos', lga='Ikeja',
        )
        active_parent = Parent.objects.create(
            first_name='Grace', last_name='Active', phone_number='08022220000', sex='Female',
            marital_status='Married', address='One Main Street', state='Lagos', lga='Ikeja',
        )
        student.parent = active_parent
        student.save(update_fields=['parent'])

        response = self.client.get(reverse('parents'))

        self.assertEqual(response.context['active_parent_count'], 1)
        self.assertEqual(len(response.context['parents']), 2)

    def test_parent_manager_rejects_missing_sex(self):
        response = self.client.post(reverse('parents'), {
            'action': 'create_parent', 'first_name': 'Grace', 'last_name': 'Lovelace',
            'phone_number': '08000000000', 'sex': '', 'marital_status': 'Married',
            'address': 'One Main Street', 'state': 'Lagos', 'lga': 'Ikeja',
        })

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Please complete all required parent fields before saving.')
        self.assertFalse(Parent.objects.filter(first_name='Grace', last_name='Lovelace').exists())

    def test_parent_creation_offers_to_link_matching_staff_phone_number(self):
        teacher = Teacher.objects.create(
            first_name='Chuks', last_name='Okafor', staff_type='Teaching',
            phone_number='08033334444', email='chuks@example.com',
        )
        create_portal_account(teacher, 'teacher', teacher.last_name)

        prompt_response = self.client.post(reverse('parents'), {
            'action': 'create_parent', 'first_name': 'Chuks', 'last_name': 'Okafor',
            'phone_number': '08033334444', 'sex': 'Male', 'marital_status': 'Married',
            'address': 'One Main Street', 'state': 'Lagos', 'lga': 'Ikeja',
        })

        self.assertContains(prompt_response, 'Existing account found')
        self.assertFalse(Parent.objects.filter(phone_number='08033334444').exists())

        link_response = self.client.post(reverse('parents'), {
            'action': 'create_parent', 'first_name': 'Chuks', 'last_name': 'Okafor',
            'phone_number': '08033334444', 'sex': 'Male', 'marital_status': 'Married',
            'address': 'One Main Street', 'state': 'Lagos', 'lga': 'Ikeja', 'link_choice': 'yes',
        }, follow=True)

        self.assertEqual(link_response.status_code, 200)
        parent = Parent.objects.get(phone_number='08033334444')
        teacher.refresh_from_db()
        self.assertEqual(parent.user, teacher.user)
        self.assertEqual(teacher.user.account_profile.role, 'teacher')

    def test_new_student_gets_role_account_with_lowercase_surname_password(self):
        classroom = ClassRoom.objects.create(name='Basic 4', section='Primary', level_number=4)
        self.client.post(reverse('students'), {
            'first_name': 'Ada', 'last_name': 'Lovelace', 'sex': 'Female', 'date_of_birth': '2015-01-01',
            'lin': 'LIN-ADA-001', 'state_of_origin': 'Lagos', 'lga_of_origin': 'Ikeja', 'program': 'Primary (PRY)',
            'current_class': classroom.name,
        })
        student = Student.objects.get(last_name='Lovelace')
        self.assertTrue(student.user.check_password('lovelace'))
        self.assertEqual(student.user.account_profile.role, 'student')

    def test_backfill_accounts_links_existing_student_and_login_routes(self):
        classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        student = Student.objects.create(
            first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01',
            state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom,
        )
        self.assertIsNone(student.user)

        call_command('backfill_accounts')

        student.refresh_from_db()
        self.assertIsNotNone(student.user)
        self.assertTrue(student.user.check_password('lovelace'))
        self.assertEqual(student.user.account_profile.role, 'student')
        self.client.logout()
        response = self.client.post(reverse('login'), {'username': student.student_id, 'password': 'lovelace'})
        self.assertRedirects(response, reverse('student_dashboard'))

    def test_cbt_exam_is_limited_to_basic_classes_and_expires_globally(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        classroom = ClassRoom.objects.create(name='Basic 4', section='Primary', level_number=4)
        subject = Subject.objects.create(name='Mathematics')
        exam = CBTExam.objects.create(subject=subject, classroom=classroom, term=term, start_time=timezone.now() - datetime.timedelta(minutes=5), end_time=timezone.now() + datetime.timedelta(minutes=5))
        question = CBTQuestion.objects.create(exam=exam, question_text='2 + 2?', option_a='4', option_b='5', option_c='6', option_d='7', correct_answer='A')
        student = Student.objects.create(first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom)
        user = get_user_model().objects.create_user(username='basic4', password='lovelace')
        student.user = user
        student.save(update_fields=['user'])
        AccountProfile.objects.create(user=user, role='student')
        self.client.force_login(user)
        response = self.client.get(reverse('cbt_exam', args=[exam.pk]))
        self.assertEqual(response.status_code, 200)
        exam.end_time = timezone.now() - datetime.timedelta(seconds=1)
        exam.save(update_fields=['end_time'])
        attempt = CBTAttempt.objects.get(exam=exam, student=student)
        response = self.client.get(reverse('cbt_exam', args=[exam.pk]))
        self.assertEqual(response.status_code, 302)
        attempt.refresh_from_db()
        self.assertEqual(attempt.status, 'expired')

    def test_live_or_completed_cbt_exam_cannot_be_deleted(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        subject = Subject.objects.create(name='Mathematics')
        exam = CBTExam.objects.create(
            subject=subject,
            classroom=classroom,
            term=term,
            start_time=timezone.now() - datetime.timedelta(minutes=5),
            end_time=timezone.now() + datetime.timedelta(minutes=60),
        )

        response = self.client.post(reverse('cbt_setup'), {'action': 'delete_exam', 'exam_id': exam.pk}, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertTrue(CBTExam.objects.filter(pk=exam.pk).exists())
        self.assertContains(response, 'Action Denied: Cannot delete an exam that is currently live or has already been completed.')

    def test_question_bank_does_not_render_global_all_questions_section(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        subject = Subject.objects.create(name='Mathematics')
        CBTExam.objects.create(subject=subject, classroom=classroom, term=term, start_time=timezone.now() + datetime.timedelta(days=1), end_time=timezone.now() + datetime.timedelta(days=2))

        response = self.client.get(reverse('cbt_questions'))

        self.assertEqual(response.status_code, 200)
        self.assertNotContains(response, 'All Questions')

    def test_question_bank_updates_existing_question_instead_of_creating_duplicate(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        subject = Subject.objects.create(name='Mathematics')
        exam = CBTExam.objects.create(
            subject=subject, classroom=classroom, term=term,
            start_time=timezone.now() + datetime.timedelta(days=1),
            end_time=timezone.now() + datetime.timedelta(days=2),
        )
        question = CBTQuestion.objects.create(
            exam=exam, question_text='Old question', option_a='Old A', option_b='Old B',
            option_c='Old C', option_d='Old D', correct_answer='A', order=3,
        )

        response = self.client.post(reverse('cbt_questions'), {
            'exam': exam.pk, 'question_id': question.pk, 'question_text': 'Updated question',
            'option_a': 'New A', 'option_b': 'New B', 'option_c': 'New C', 'option_d': 'New D',
            'correct_answer': 'C',
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')

        self.assertEqual(response.status_code, 200)
        question.refresh_from_db()
        self.assertEqual(CBTQuestion.objects.filter(exam=exam).count(), 1)
        self.assertEqual(question.question_text, 'Updated question')
        self.assertEqual(question.correct_answer, 'C')
        self.assertEqual(question.order, 3)

    def test_question_bank_rejects_live_question_update(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        subject = Subject.objects.create(name='Mathematics')
        exam = CBTExam.objects.create(
            subject=subject, classroom=classroom, term=term,
            start_time=timezone.now() - datetime.timedelta(minutes=1),
            end_time=timezone.now() + datetime.timedelta(hours=1),
        )
        question = CBTQuestion.objects.create(
            exam=exam, question_text='Original', option_a='A', option_b='B',
            option_c='C', option_d='D', correct_answer='A', order=1,
        )

        response = self.client.post(reverse('cbt_questions'), {
            'exam': exam.pk, 'question_id': question.pk, 'question_text': 'Changed',
            'option_a': 'A', 'option_b': 'B', 'option_c': 'C', 'option_d': 'D',
            'correct_answer': 'A',
        }, HTTP_X_REQUESTED_WITH='XMLHttpRequest')

        self.assertEqual(response.status_code, 403)
        self.assertIn('Exam is currently live or completed', response.json()['message'])
        question.refresh_from_db()
        self.assertEqual(question.question_text, 'Original')

    def test_student_dashboard_hides_attempted_exams_from_message_center(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        subject = Subject.objects.create(name='Mathematics')
        exam = CBTExam.objects.create(
            subject=subject, classroom=classroom, term=term,
            start_time=timezone.now() - datetime.timedelta(minutes=5),
            end_time=timezone.now() + datetime.timedelta(hours=1),
        )
        student = Student.objects.create(
            first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01',
            state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)',
            current_class=classroom,
        )
        user = get_user_model().objects.create_user(username='dashboard-student', password='pass')
        student.user = user
        student.save(update_fields=['user'])
        AccountProfile.objects.create(user=user, role='student')
        StudentExamSession.objects.create(student=student, exam=exam, is_completed=True, score=1)

        self.client.force_login(user)
        response = self.client.get(reverse('student_dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Class:</span> Primary 4')
        self.assertNotContains(response, '{{ student_class.name }}')
        self.assertContains(response, 'LIN-***-LOCKED')
        self.assertContains(response, 'Access Restricted: Please contact the Proprietor to unlock and view this Learner Identification Number.')
        self.assertContains(response, 'Priority Message Center')
        self.assertContains(response, 'No priority messages are available.')
        self.assertNotContains(response, 'Mathematics CBT Assessment Available')
        self.assertNotContains(response, 'Start Exam')

    def test_lin_access_management_searches_and_updates_visibility(self):
        student = Student.objects.create(first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', lin='LIN-ADA-001')
        Student.objects.create(first_name='Grace', last_name='Hopper', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', lin='LIN-GRACE-001')

        response = self.client.get(reverse('lin_access_management'), {'q': 'Lovelace'})

        self.assertContains(response, 'Ada')
        self.assertNotContains(response, 'Grace')
        response = self.client.post(reverse('lin_access_management'), {'student_id': student.pk, 'is_lin_visible': '1'}, HTTP_X_REQUESTED_WITH='XMLHttpRequest')
        student.refresh_from_db()
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json(), {'ok': True, 'is_lin_visible': True})
        self.assertTrue(student.is_lin_visible)

    def test_student_dashboard_priority_message_center_uses_instructions_view_link_for_open_exam(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        subject = Subject.objects.create(name='Mathematics')
        exam = CBTExam.objects.create(
            subject=subject, classroom=classroom, term=term,
            start_time=timezone.now() - datetime.timedelta(minutes=5),
            end_time=timezone.now() + datetime.timedelta(hours=1),
        )
        student = Student.objects.create(
            first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01',
            state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)',
            current_class=classroom,
        )
        user = get_user_model().objects.create_user(username='message-center-student', password='pass')
        student.user = user
        student.save(update_fields=['user'])
        AccountProfile.objects.create(user=user, role='student')

        self.client.force_login(user)
        response = self.client.get(reverse('student_dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Priority Message Center')
        self.assertContains(response, 'View')
        self.assertContains(response, reverse('cbt_instructions', args=[exam.pk]))
        self.assertNotContains(response, 'Start Exam')

    def test_student_dashboard_shows_promoted_notice_and_report_card_link(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='Third Term')
        classroom = ClassRoom.objects.create(name='Primary 6', section='Primary', level_number=6)
        student = Student.objects.create(
            first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01',
            state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom,
        )
        user = get_user_model().objects.create_user(username='promoted-student', password='pass')
        student.user = user
        student.save(update_fields=['user'])
        AccountProfile.objects.create(user=user, role='student')
        record = StudentTermRecord.objects.create(student=student, term=term, promotion_status='Promoted')

        self.client.force_login(user)
        response = self.client.get(reverse('student_dashboard'))

        self.assertContains(response, 'Notice: You have been promoted to Primary 6.')
        self.assertContains(response, reverse('dismiss_promotion_notice'))

        response = self.client.get(reverse('dismiss_promotion_notice'), follow=True)

        record.refresh_from_db()
        self.assertTrue(record.promotion_notice_dismissed)
        self.assertRedirects(response, reverse('student_report_hub'))
        response = self.client.get(reverse('student_dashboard'))
        self.assertNotContains(response, 'Notice: You have been promoted to Primary 6.')

    def test_student_report_hub_shows_unpublished_empty_and_available_states(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        student = Student.objects.create(first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom)
        user = get_user_model().objects.create_user(username='report-hub-student', password='pass')
        student.user = user
        student.save(update_fields=['user'])
        AccountProfile.objects.create(user=user, role='student')
        self.client.force_login(user)

        response = self.client.get(reverse('student_report_hub'), {'session': session.pk, 'term': term.pk})
        self.assertContains(response, 'This report card has not been published yet.')

        term.reports_published = True
        term.save(update_fields=['reports_published'])
        ResultAccessFee.objects.update_or_create(student=student, term=term, session=session, defaults={'amount': 200, 'is_paid': True})
        response = self.client.get(reverse('student_report_hub'), {'session': session.pk, 'term': term.pk})
        self.assertContains(response, 'No academic records were found for Ada in this term.')

        SubjectResult.objects.create(student=student, term=term, subject=Subject.objects.create(name='Mathematics'))
        response = self.client.get(reverse('student_report_hub'), {'session': session.pk, 'term': term.pk})
        self.assertContains(response, 'View Report Card')

        ResultAccessFee.objects.filter(student=student, term=term).update(is_paid=False)
        response = self.client.get(reverse('student_report_hub'), {'session': session.pk, 'term': term.pk})
        self.assertContains(response, 'Result Access charge for this term has not been paid yet.')

        term.reports_published = False
        term.save(update_fields=['reports_published'])
        response = self.client.get(reverse('student_report_hub'), {'session': session.pk, 'term': term.pk})
        self.assertContains(response, 'This report card has not been published yet.')

    def test_student_report_hub_blocks_results_when_prior_term_fees_are_outstanding(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        first_term = AcademicTerm.objects.create(session=session, term_name='First Term')
        third_term = AcademicTerm.objects.create(session=session, term_name='Third Term', is_active=True, reports_published=True)
        classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        student = Student.objects.create(first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom)
        user = get_user_model().objects.create_user(username='debt-report-hub-student', password='pass')
        student.user = user
        student.save(update_fields=['user'])
        AccountProfile.objects.create(user=user, role='student')
        StudentFeeAccount.objects.create(student=student, term=first_term, session=session, total_billed=5000, amount_paid=2000)
        SubjectResult.objects.create(student=student, term=third_term, subject=Subject.objects.create(name='Mathematics'))
        self.client.force_login(user)

        response = self.client.get(reverse('student_report_hub'), {'session': session.pk, 'term': third_term.pk})

        self.assertContains(response, 'outstanding balance of ₦3,000.00')
        self.assertNotContains(response, 'View Report Card')

        response = self.client.get(reverse('report_card', args=[student.pk]), {'session': session.pk, 'term': third_term.pk})

        self.assertTemplateUsed(response, 'portal/report_locked.html')
        self.assertContains(response, '₦3,000.00')

    def test_parent_report_hub_blocks_child_results_when_prior_term_fees_are_outstanding(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        first_term = AcademicTerm.objects.create(session=session, term_name='First Term')
        third_term = AcademicTerm.objects.create(session=session, term_name='Third Term', is_active=True, reports_published=True)
        classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        parent = Parent.objects.create(first_name='Grace', last_name='Lovelace', phone_number='08000000000', sex='Female', marital_status='Married', address='Address', state='Lagos', lga='Ikeja')
        student = Student.objects.create(first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom, parent=parent)
        user = get_user_model().objects.create_user(username='debt-report-hub-parent', password='pass')
        parent.user = user
        parent.save(update_fields=['user'])
        AccountProfile.objects.create(user=user, role='parent')
        StudentFeeAccount.objects.create(student=student, term=first_term, session=session, total_billed=5000, amount_paid=2000)
        SubjectResult.objects.create(student=student, term=third_term, subject=Subject.objects.create(name='Mathematics'))
        self.client.force_login(user)

        response = self.client.get(reverse('student_report_hub'), {'session': session.pk, 'term': third_term.pk})

        self.assertContains(response, 'outstanding balance of ₦3,000.00')
        self.assertNotContains(response, 'View Report Card')

        response = self.client.get(reverse('report_card', args=[student.pk]), {'session': session.pk, 'term': third_term.pk})

        self.assertTemplateUsed(response, 'portal/report_locked.html')
        self.assertContains(response, '₦3,000.00')

    def test_parent_dashboard_shows_cumulative_prior_term_balance(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        first_term = AcademicTerm.objects.create(session=session, term_name='First Term')
        active_term = AcademicTerm.objects.create(session=session, term_name='Second Term', is_active=True)
        classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        parent = Parent.objects.create(first_name='Grace', last_name='Lovelace', phone_number='08000000000', sex='Female', marital_status='Married', address='Address', state='Lagos', lga='Ikeja')
        student = Student.objects.create(first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom, parent=parent)
        user = get_user_model().objects.create_user(username='parent-dashboard-debt', password='pass')
        parent.user = user
        parent.save(update_fields=['user'])
        AccountProfile.objects.create(user=user, role='parent')
        StudentFeeAccount.objects.create(student=student, term=first_term, session=session, total_billed=5000, amount_paid=2000)
        StudentFeeAccount.objects.create(student=student, term=active_term, session=session, total_billed=7000, amount_paid=7000)
        self.client.force_login(user)

        response = self.client.get(reverse('parent_dashboard'))

        self.assertContains(response, 'Total Outstanding Balance')
        self.assertContains(response, '₦3,000.00')
        self.assertNotContains(response, 'Not billed')

    def test_student_current_fee_account_prefers_active_account_and_falls_back_to_latest(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        first_term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        student = Student.objects.create(
            first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01',
            state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom,
        )
        account = StudentFeeAccount.objects.create(student=student, term=first_term, session=session, total_billed=5000)

        self.assertEqual(student.current_fee_account, account)
        self.assertEqual(student.current_fee_account.total_outstanding, 5000)

        AcademicTerm.objects.filter(pk=first_term.pk).update(is_active=False)
        second_term = AcademicTerm.objects.create(session=session, term_name='Second Term', is_active=True)
        self.assertEqual(student.current_fee_account, account)
        self.assertEqual(student.current_fee_account.term_id, first_term.pk)
        self.assertNotEqual(student.current_fee_account.term_id, second_term.pk)

    def test_parent_report_hub_filters_to_selected_child(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True, reports_published=True)
        classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        parent = Parent.objects.create(first_name='Grace', last_name='Lovelace', phone_number='08000000000', sex='Female', marital_status='Married', address='Address', state='Lagos', lga='Ikeja')
        first = Student.objects.create(first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom, parent=parent)
        second = Student.objects.create(first_name='Augusta', last_name='Lovelace', sex='Female', date_of_birth='2016-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom, parent=parent)
        user = get_user_model().objects.create_user(username='selected-child-parent', password='pass')
        parent.user = user
        parent.save(update_fields=['user'])
        AccountProfile.objects.create(user=user, role='parent')
        self.client.force_login(user)

        response = self.client.get(reverse('student_report_hub'), {'session': session.pk, 'term': term.pk, 'student': second.pk})

        self.assertEqual(len(response.context['report_cards']), 1)
        self.assertEqual(response.context['report_cards'][0]['student'], second)
        self.assertContains(response, 'Select Child')

    def test_bursary_payment_clears_previous_term_before_current_term(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        first_term = AcademicTerm.objects.create(session=session, term_name='First Term')
        second_term = AcademicTerm.objects.create(session=session, term_name='Second Term', is_active=True)
        classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        student = Student.objects.create(first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom)
        previous_account = StudentFeeAccount.objects.create(student=student, term=first_term, session=session, total_billed=5000)
        current_account = StudentFeeAccount.objects.create(student=student, term=second_term, session=session, total_billed=7000)

        response = self.client.post(reverse('bursary_dashboard'), {
            'action': 'record_payment', 'account_id': current_account.pk, 'amount_paid': '6000',
        }, follow=True)

        previous_account.refresh_from_db()
        current_account.refresh_from_db()
        self.assertEqual(previous_account.amount_paid, 5000)
        self.assertTrue(previous_account.is_cleared)
        self.assertEqual(current_account.amount_paid, 1000)
        self.assertFalse(current_account.is_cleared)
        self.assertContains(response, 'oldest outstanding term balances first')

        response = self.client.post(reverse('bursary_dashboard'), {
            'action': 'toggle_clearance', 'account_id': current_account.pk, 'is_cleared': '1',
        }, follow=True)

        current_account.refresh_from_db()
        self.assertFalse(current_account.is_cleared)
        self.assertContains(response, 'Clear all previous and current term balances')

    def test_bursary_payment_can_target_compulsory_or_optional_fee_item(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        student = Student.objects.create(
            first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01',
            state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom,
        )
        structure = FeeStructure.objects.create(classroom=classroom, term=term, session=session)
        compulsory_item = FeeStructureItem.objects.create(fee_structure=structure, description='Tuition', amount=5000, is_compulsory=True)
        optional_item = FeeStructureItem.objects.create(fee_structure=structure, description='Excursion', amount=2000, is_compulsory=False)
        account = StudentFeeAccount.objects.get(student=student, term=term, session=session)

        compulsory_response = self.client.post(reverse('bursary_dashboard'), {
            'action': 'record_payment', 'account_id': account.pk, 'fee_item_id': compulsory_item.pk, 'amount_paid': '3000',
        })
        self.assertRedirects(compulsory_response, reverse('bursary_dashboard'))
        account.refresh_from_db()
        self.assertEqual(account.amount_paid, 3000)
        self.assertEqual(FeePayment.objects.get(account=account).fee_item, compulsory_item)

        optional_response = self.client.post(reverse('bursary_dashboard'), {
            'action': 'record_payment', 'account_id': account.pk, 'fee_item_id': optional_item.pk, 'amount_paid': '1500',
        })
        self.assertRedirects(optional_response, reverse('bursary_dashboard'))
        account.refresh_from_db()
        self.assertEqual(account.amount_paid, 3000)
        self.assertEqual(FeePayment.objects.get(account=account, fee_item=optional_item).amount, 1500)

        self.client.post(reverse('bursary_dashboard'), {
            'action': 'record_payment', 'account_id': account.pk, 'fee_item_id': optional_item.pk, 'amount_paid': '600',
        })
        self.assertEqual(FeePayment.objects.filter(account=account, fee_item=optional_item).count(), 1)

    def test_bursary_dashboard_filters_accounts_by_selected_historical_term(self):
        historical_session = AcademicSession.objects.create(name='2025/2026')
        historical_term = AcademicTerm.objects.create(session=historical_session, term_name='Third Term')
        active_session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        active_term = AcademicTerm.objects.create(session=active_session, term_name='First Term', is_active=True)
        classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        student = Student.objects.create(first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom)
        historical_account = StudentFeeAccount.objects.create(student=student, term=historical_term, session=historical_session, total_billed=5000)
        StudentFeeAccount.objects.create(student=student, term=active_term, session=active_session, total_billed=7000)

        response = self.client.get(reverse('bursary_dashboard'), {
            'session': historical_session.pk,
            'term': historical_term.pk,
            'classroom': classroom.pk,
        })

        self.assertEqual(response.context['selected_session_obj'], historical_session)
        self.assertEqual(response.context['selected_term_obj'], historical_term)
        self.assertEqual(response.context['accounts'], [historical_account])

    def test_bursary_dashboard_searches_student_names_with_existing_filters(self):
        admin = get_user_model().objects.create_superuser(
            username='bursary-search-admin',
            email='bursary-search@example.com',
            password='pass',
        )
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        matching_student = Student.objects.create(
            first_name='Augusta', last_name='Lovelace', sex='Female', date_of_birth='2016-01-01',
            state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom,
        )
        nonmatching_student = Student.objects.create(
            first_name='Ada', last_name='Byron', sex='Female', date_of_birth='2015-01-01',
            state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom,
        )
        matching_account = StudentFeeAccount.objects.create(
            student=matching_student, term=term, session=session, total_billed=5000,
        )
        StudentFeeAccount.objects.create(
            student=nonmatching_student, term=term, session=session, total_billed=5000,
        )
        self.client.force_login(admin)

        response = self.client.get(reverse('bursary_dashboard'), {
            'session': session.pk,
            'term': term.pk,
            'classroom': classroom.pk,
            'student': 'lovelace augusta',
        })

        self.assertEqual(response.context['accounts'], [matching_account])
        self.assertEqual(response.context['student_search'], 'lovelace augusta')
        self.assertContains(response, 'name="student"')
        self.assertNotContains(response, 'id="page-transition-loader"')
        self.assertNotContains(response, 'positionStandaloneDropdowns')
        self.assertNotContains(response, 'dropdownObserver')
        self.assertEqual(response.content.count(b'class="relative profile-select-wrap"'), 3)
        self.assertContains(response, '#payment-modal {')
        self.assertContains(response, 'z-index: 12000 !important')
        self.assertContains(response, 'grid-template-columns: minmax(0, 1fr)')
        self.assertContains(response, 'overflow-wrap: anywhere')
        self.assertContains(response, '#payment-modal.is-open > div')
        self.assertContains(response, 'transform: translateY(12px) scale(.96)')
        self.assertContains(response, 'paymentModalCloseTimer')
        self.assertContains(response, "event.key === 'Escape'")

    def test_bursary_dashboard_provisions_missing_account_for_historical_enrollment(self):
        historical_session = AcademicSession.objects.create(name='2025/2026')
        historical_term = AcademicTerm.objects.create(session=historical_session, term_name='Third Term')
        classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        student = Student.objects.create(first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom)
        TermEnrollment.objects.create(student=student, term=historical_term, classroom=classroom)
        structure = FeeStructure.objects.create(classroom=classroom, term=historical_term, session=historical_session)
        FeeStructureItem.objects.create(fee_structure=structure, description='Tuition Fee', amount=7500, is_compulsory=True)

        response = self.client.get(reverse('bursary_dashboard'), {
            'session': historical_session.pk,
            'term': historical_term.pk,
            'classroom': classroom.pk,
        })

        account = StudentFeeAccount.objects.get(student=student, term=historical_term, session=historical_session)
        self.assertEqual(account.total_billed, 7500)
        self.assertEqual(response.context['accounts'], [account])

    def test_fee_structure_bills_only_compulsory_items(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        student = Student.objects.create(first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom)
        structure = FeeStructure.objects.create(classroom=classroom, term=term, session=session)
        FeeStructureItem.objects.create(fee_structure=structure, description='Tuition Fee', amount=5000, is_compulsory=True)
        FeeStructureItem.objects.create(fee_structure=structure, description='Excursion', amount=2000, is_compulsory=False)

        self.assertEqual(structure.compulsory_total, 5000)
        self.assertEqual(structure.optional_total, 2000)
        account = StudentFeeAccount.objects.get(student=student, term=term, session=session)
        self.assertEqual(account.total_billed, 5000)

    def test_generate_all_class_invoices_creates_missing_accounts_across_classes(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        classroom_one = ClassRoom.objects.create(name='Primary 1', section='Primary', level_number=1)
        classroom_two = ClassRoom.objects.create(name='Primary 2', section='Primary', level_number=2)
        student_one = Student.objects.create(first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom_one, status='Active')
        student_two = Student.objects.create(first_name='Grace', last_name='Hopper', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom_two, status='Active')

        response = self.client.post(reverse('generate_all_class_invoices'), {'session': session.pk, 'term': term.pk})

        self.assertEqual(response.status_code, 200)
        data = response.json()
        self.assertEqual(data['generated'], 2)
        self.assertEqual(data['already_existing'], 0)
        self.assertEqual(data['status'], 'all_generated')
        self.assertTrue(StudentFeeAccount.objects.filter(student=student_one, term=term, session=session).exists())
        self.assertTrue(StudentFeeAccount.objects.filter(student=student_two, term=term, session=session).exists())

    def test_generate_all_class_invoices_is_idempotent_and_never_duplicates(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        classroom = ClassRoom.objects.create(name='Primary 1', section='Primary', level_number=1)
        Student.objects.create(first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom, status='Active')

        first_response = self.client.post(reverse('generate_all_class_invoices'), {'session': session.pk, 'term': term.pk})
        second_response = self.client.post(reverse('generate_all_class_invoices'), {'session': session.pk, 'term': term.pk})

        self.assertEqual(first_response.json()['generated'], 1)
        self.assertEqual(second_response.json()['generated'], 0)
        self.assertEqual(second_response.json()['already_existing'], 1)
        self.assertEqual(second_response.json()['status'], 'all_generated')
        self.assertEqual(StudentFeeAccount.objects.filter(term=term, session=session).count(), 1)

    def test_bursary_dashboard_reports_partial_invoice_generation_status(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        classroom_one = ClassRoom.objects.create(name='Primary 1', section='Primary', level_number=1)
        classroom_two = ClassRoom.objects.create(name='Primary 2', section='Primary', level_number=2)
        Student.objects.create(first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom_one, status='Active')
        Student.objects.create(first_name='Grace', last_name='Hopper', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom_two, status='Active')
        self.client.post(reverse('generate_all_class_invoices'), {'session': session.pk, 'term': term.pk})
        StudentFeeAccount.objects.filter(student__current_class=classroom_two).delete()

        response = self.client.get(reverse('bursary_dashboard'), {'session': session.pk, 'term': term.pk})

        self.assertEqual(response.context['invoice_generation_status']['state'], 'partial')

    def test_student_report_hub_prompts_when_no_report_period_is_selected(self):
        student = Student.objects.create(first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)')
        user = get_user_model().objects.create_user(username='empty-report-hub-student', password='pass')
        student.user = user
        student.save(update_fields=['user'])
        AccountProfile.objects.create(user=user, role='student')
        self.client.force_login(user)

        response = self.client.get(reverse('student_report_hub'))

        self.assertContains(response, 'Please select an academic session and term above to view results.')

    def test_student_cbt_instructions_screen_links_to_secure_exam_start(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        subject = Subject.objects.create(name='Mathematics')
        exam = CBTExam.objects.create(
            subject=subject, classroom=classroom, term=term,
            start_time=timezone.now() - datetime.timedelta(minutes=5),
            end_time=timezone.now() + datetime.timedelta(hours=1),
        )
        student = Student.objects.create(
            first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01',
            state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)',
            current_class=classroom,
        )
        user = get_user_model().objects.create_user(username='instructions-student', password='pass')
        student.user = user
        student.save(update_fields=['user'])
        AccountProfile.objects.create(user=user, role='student')

        self.client.force_login(user)
        response = self.client.get(reverse('cbt_instructions', args=[exam.pk]))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Start Now')
        self.assertContains(response, reverse('cbt_exam', args=[exam.pk]))

    def test_cbt_results_page_targets_primary_and_basic_4_and_6_only(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        primary_4 = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        primary_6 = ClassRoom.objects.create(name='Primary 6', section='Primary', level_number=6)
        basic_4 = ClassRoom.objects.create(name='Basic 4', section='Primary', level_number=4)
        other_class = ClassRoom.objects.create(name='Primary 5', section='Primary', level_number=5)
        mathematics = Subject.objects.create(name='Mathematics')
        verbal = Subject.objects.create(name='Verbal Reasoning')
        response = self.client.get(reverse('cbt_results'), {'session': session.pk, 'term': term.pk, 'classroom': primary_4.pk, 'subject': mathematics.name})

        self.assertEqual(response.status_code, 200)
        self.assertIn(primary_4, response.context['classrooms'])
        self.assertIn(primary_6, response.context['classrooms'])
        self.assertIn(basic_4, response.context['classrooms'])
        self.assertNotIn(other_class, response.context['classrooms'])
        self.assertNotIn(verbal, response.context['subjects'])

    def test_cbt_results_filters_accept_numeric_ids_and_text_names(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        primary_4 = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        mathematics = Subject.objects.create(name='Mathematics')
        CBTExam.objects.create(subject=mathematics, classroom=primary_4, term=term, start_time=timezone.now(), end_time=timezone.now() + datetime.timedelta(hours=1))

        id_response = self.client.get(reverse('cbt_results'), {
            'session': str(session.pk),
            'term': str(term.pk),
            'classroom': str(primary_4.pk),
            'subject': mathematics.name,
        })
        text_response = self.client.get(reverse('cbt_results'), {
            'session': session.name,
            'term': term.term_name,
            'classroom': primary_4.name,
            'subject': mathematics.name,
        })

        self.assertEqual(id_response.status_code, 200)
        self.assertEqual(text_response.status_code, 200)
        self.assertIsNotNone(id_response.context['selected_exam'])
        self.assertIsNotNone(text_response.context['selected_exam'])

    def test_delete_submission_clears_cbt_attempt_and_score(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        subject = Subject.objects.create(name='Mathematics')
        exam = CBTExam.objects.create(subject=subject, classroom=classroom, term=term, start_time=timezone.now(), end_time=timezone.now() + datetime.timedelta(hours=1))
        question = CBTQuestion.objects.create(exam=exam, question_text='2 + 2?', option_a='4', option_b='5', option_c='6', option_d='7', correct_answer='A', order=1)
        student = Student.objects.create(first_name='Test', last_name='Student', sex='Male', date_of_birth='2014-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom)
        session_record = StudentExamSession.objects.create(student=student, exam=exam, is_completed=True, score=1, responses={str(question.pk): 'A'})
        attempt = CBTAttempt.objects.create(exam=exam, student=student, status='submitted', score=1, submitted_at=timezone.now())
        CBTResponse.objects.create(attempt=attempt, question=question, answer='A')

        response = self.client.post(reverse('cbt_results'), {'action': 'delete_submission', 'session_id': session_record.pk}, follow=True)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(StudentExamSession.objects.filter(pk=session_record.pk).exists())
        self.assertFalse(CBTAttempt.objects.filter(pk=attempt.pk).exists())
        self.assertFalse(CBTResponse.objects.filter(attempt=attempt).exists())

    def test_student_exam_session_records_submission_time(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        classroom = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        subject = Subject.objects.create(name='Mathematics')
        exam = CBTExam.objects.create(subject=subject, classroom=classroom, term=term, start_time=timezone.now(), end_time=timezone.now() + datetime.timedelta(hours=1))
        student = Student.objects.create(first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom)
        exam_session = StudentExamSession.objects.create(student=student, exam=exam, is_completed=True, score=1)
        exam_session.submitted_at = timezone.now()
        exam_session.save(update_fields=['submitted_at'])

        exam_session.refresh_from_db()
        self.assertIsNotNone(exam_session.submitted_at)

    def test_subject_result_calculates_exam_and_grand_total(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        subject = Subject.objects.create(name='English')
        student = Student.objects.create(first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)')
        result = SubjectResult.objects.create(student=student, term=term, subject=subject, continuous_assessment=25, cbt_obj=24, theory=35)
        self.assertEqual(result.exam_total, 59)
        self.assertEqual(result.total, 84)

    def test_dashboard_exposes_total_parents_and_attendance_metrics(self):
        Parent.objects.create(
            name='A Parent', phone_number='08000000000', sex='Female', marital_status='Married',
            address='Address', state='Lagos', lga='Ikeja',
        )

        response = self.client.get(reverse('dashboard'))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Total Parents')
        self.assertContains(response, 'Daily attendance')

    def test_admin_subpages_have_explicit_routes(self):
        for route_name, page_title in [
            ('cbt_setup', 'Exam Setup'),
            ('cbt_questions', 'Question Bank'),
            ('results_process', 'Result Processing'),
            ('results_uploads', 'Result Uploads'),
        ]:
            response = self.client.get(reverse(route_name))
            self.assertEqual(response.status_code, 200)
            self.assertContains(response, page_title)

    def test_class_subjects_crud(self):
        classroom = ClassRoom.objects.create(name='Primary 1', section='Primary', level_number=1)
        response = self.client.get(reverse('class_subjects'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Class Subject Directory')

        response = self.client.post(reverse('class_subjects'), {
            'action': 'add_subject', 'classroom': classroom.pk, 'subject_name': 'Mathematics',
        })
        self.assertRedirects(response, reverse('class_subjects'))
        assignment = ClassRoomSubject.objects.get(class_room=classroom)
        self.assertEqual(assignment.subject.name, 'Mathematics')

        self.client.post(reverse('class_subjects'), {
            'action': 'edit_subject', 'subject': assignment.subject.pk, 'subject_name': 'Advanced Mathematics',
        })
        assignment.refresh_from_db()
        self.assertEqual(assignment.subject.name, 'Advanced Mathematics')

        self.client.post(reverse('class_subjects'), {
            'action': 'delete_subject', 'subject': assignment.subject.pk,
        })
        self.assertFalse(ClassRoomSubject.objects.filter(pk=assignment.pk).exists())

    def test_attendance_submission_updates_existing_records(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        week = AcademicWeek.objects.create(term=term, week_number=1, start_date=datetime.date(2026, 9, 7), end_date=datetime.date(2026, 9, 11))
        classroom = ClassRoom.objects.create(name='Primary 1', section='Primary', level_number=1)
        student = Student.objects.create(
            first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01',
            state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom,
        )
        attendance_date = week.start_date
        register = AttendanceRegister.objects.create(classroom=classroom, session=session, date=attendance_date)
        Attendance.objects.create(register=register, student=student, classroom=classroom, session=session, date=attendance_date, status='Present')

        response = self.client.post(reverse('attendance'), {
            'action': 'save_attendance', 'classroom': classroom.pk, 'week': week.pk, 'day': 0,
            f'status_{student.pk}': 'Absent',
        })

        self.assertEqual(response.status_code, 302)
        self.assertEqual(Attendance.objects.filter(student=student, date=attendance_date).count(), 1)
        self.assertEqual(Attendance.objects.get(student=student, date=attendance_date).status, 'Absent')

    def test_clear_attendance_removes_register_and_entries(self):
        self.user.is_superuser = True
        self.user.save(update_fields=['is_superuser'])
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        week = AcademicWeek.objects.create(term=term, week_number=1, start_date=datetime.date(2026, 9, 7), end_date=datetime.date(2026, 9, 11))
        classroom = ClassRoom.objects.create(name='Primary 1', section='Primary', level_number=1)
        student = Student.objects.create(
            first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01',
            state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom,
        )
        Attendance.objects.create(
            register=AttendanceRegister.objects.create(classroom=classroom, session=session, date=week.start_date),
            student=student, classroom=classroom, session=session, date=week.start_date, status='Present',
        )

        response = self.client.post(reverse('clear_attendance'), {
            'classroom': classroom.pk, 'date': week.start_date.isoformat(), 'week': week.pk, 'day': 0,
        })

        self.assertEqual(response.status_code, 302)
        self.assertFalse(Attendance.objects.filter(classroom=classroom, date=week.start_date).exists())
        self.assertFalse(AttendanceRegister.objects.filter(classroom=classroom, date=week.start_date).exists())

    def test_parent_profile_update_and_student_status_sync(self):
        parent = Parent.objects.create(
            first_name='Grace', last_name='Lovelace', phone_number='08000000000', sex='Female',
            marital_status='Married', address='Address', state='Lagos', lga='Ikeja',
        )
        student = Student.objects.create(
            first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01',
            state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', parent=parent,
        )

        self.client.post(reverse('parent_profile', args=[parent.pk]), {
            'action': 'update_parent', 'first_name': 'Grace', 'last_name': 'Byron', 'middle_name': '',
            'phone_number': '08111111111', 'sex': 'Female', 'marital_status': 'Married',
            'address': 'Updated address', 'state': 'Lagos', 'lga': 'Ikeja',
        })
        parent.refresh_from_db()
        self.assertEqual(parent.last_name, 'Byron')
        self.assertEqual(parent.address, 'Updated address')
        self.assertEqual(parent.status, 'Active')

        self.client.post(reverse('student_profile', args=[student.pk]), {'action': 'update_status', 'status': 'Graduated'})
        parent.refresh_from_db()
        self.assertEqual(parent.status, 'Active')

    def test_parent_profile_renders_and_links_child(self):
        parent = Parent.objects.create(
            first_name='Grace', last_name='Lovelace', phone_number='08000000000', sex='Female',
            marital_status='Married', address='Address', state='Lagos', lga='Ikeja',
        )
        student = Student.objects.create(
            first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01',
            state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)',
        )

        response = self.client.get(reverse('parent_profile', args=[parent.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Parent Details')
        self.assertContains(response, 'Linked Children')
        self.assertContains(response, 'Search unlinked students')
        self.assertContains(response, f'data-value="{student.pk}"')

        self.client.post(reverse('parent_profile', args=[parent.pk]), {'action': 'link_student', 'student': student.pk})
        student.refresh_from_db()
        self.assertEqual(student.parent, parent)

    def test_parent_profile_edit_keeps_status_backend_controlled(self):
        parent = Parent.objects.create(
            first_name='Grace', last_name='Lovelace', phone_number='08000000000', sex='Female',
            marital_status='Married', address='Address', state='Lagos', lga='Ikeja', status='Inactive',
        )
        student = Student.objects.create(
            first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01',
            state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)',
        )

        response = self.client.post(reverse('parent_profile', args=[parent.pk]), {
            'action': 'link_student', 'student': student.pk,
        }, follow=True)
        self.assertEqual(response.status_code, 200)
        parent.refresh_from_db()
        self.assertEqual(parent.status, 'Active')

        response = self.client.post(reverse('parent_profile', args=[parent.pk]), {
            'action': 'update_parent', 'first_name': 'Grace', 'last_name': 'Lovelace',
            'middle_name': '', 'phone_number': '08000000000', 'sex': 'Female',
            'email': '', 'religion': '', 'occupation': '', 'marital_status': 'Married',
            'address': 'Updated address', 'state': 'Lagos', 'lga': 'Ikeja',
        }, follow=True)
        self.assertEqual(response.status_code, 200)
        parent.refresh_from_db()
        self.assertEqual(parent.status, 'Active')
        self.assertEqual(parent.address, 'Updated address')

    def test_duplicate_week_generation_shows_error_message(self):
        session = AcademicSession.objects.create(name='2027/2028', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        monday = datetime.date(2027, 9, 6)
        AcademicWeek.objects.create(term=term, week_number=1, start_date=monday, end_date=monday + datetime.timedelta(days=4))

        response = self.client.post(
            reverse('academic_calendar'),
            {'action': 'generate_weeks', 'term': term.pk, 'start_date': monday.isoformat()},
            follow=True,
        )

        self.assertContains(response, 'The 15 weeks have already been generated for this term.')

    def test_delete_weeks_removes_only_selected_term_weeks(self):
        session = AcademicSession.objects.create(name='2027/2028', is_active=True)
        selected_term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        other_term = AcademicTerm.objects.create(session=session, term_name='Second Term', is_active=False)
        monday = datetime.date(2027, 9, 6)
        AcademicWeek.objects.create(term=selected_term, week_number=1, start_date=monday, end_date=monday + datetime.timedelta(days=4))
        AcademicWeek.objects.create(term=other_term, week_number=1, start_date=monday, end_date=monday + datetime.timedelta(days=4))

        response = self.client.post(
            reverse('academic_calendar'),
            {'action': 'delete_weeks', 'term': selected_term.pk},
            follow=True,
        )

        self.assertContains(response, '1 generated academic weeks deleted successfully.')
        self.assertFalse(AcademicWeek.objects.filter(term=selected_term).exists())
        self.assertTrue(AcademicWeek.objects.filter(term=other_term).exists())

    def test_week_generation_requires_term_and_start_date(self):
        response = self.client.post(
            reverse('academic_calendar'),
            {'action': 'generate_weeks'},
            follow=True,
        )

        self.assertContains(response, 'Please select both an active term and a starting date.')

    def test_attendance_none_ids_render_without_crashing(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)

        response = self.client.get(
            reverse('attendance'),
            {'classroom': 'None', 'week': 'None', 'day': 'None'},
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Please select a valid classroom.')

    def test_attendance_weekday_options_use_week_start_date(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='First Term', is_active=True)
        week = AcademicWeek.objects.create(
            term=term,
            week_number=1,
            start_date=datetime.date(2026, 8, 24),
            end_date=datetime.date(2026, 8, 28),
        )
        classroom = ClassRoom.objects.create(name='Primary 1', section='Primary', level_number=1)

        response = self.client.get(
            reverse('attendance'),
            {'classroom': classroom.pk, 'week': week.pk, 'day': '2'},
        )

        wednesday = response.context['attendance_days'][2]
        self.assertEqual(wednesday['label'], 'Wednesday')
        self.assertEqual(wednesday['date'], datetime.date(2026, 8, 26))

    def test_duplicate_term_creation_shows_error_message(self):
        session = AcademicSession.objects.create(name='2028/2029', is_active=True)
        AcademicTerm.objects.create(session=session, term_name='Second Term', is_active=False)

        response = self.client.post(
            reverse('academic_calendar'),
            {'action': 'create_term', 'session': session.pk, 'term_name': 'Second Term'},
            follow=True,
        )

        self.assertContains(response, 'This academic term already exists.')

    def test_duplicate_student_creation_shows_error_message(self):
        self.client.post(
            reverse('students'),
            {
                'first_name': 'Ada',
                'last_name': 'Lovelace',
                'sex': 'Female',
                'date_of_birth': '1998-12-10',
                'lin': 'LIN-ADA-002',
                'state_of_origin': 'Lagos',
                'lga_of_origin': 'Eti-Osa',
                'program': 'Primary (PRY)',
                'current_class': '',
                'phone_number': '08000000000',
                'religion': 'Christianity',
                'email': 'ada@example.com',
                'physically_challenged': '',
            },
            follow=True,
        )

        response = self.client.post(
            reverse('students'),
            {
                'first_name': 'Ada',
                'last_name': 'Lovelace',
                'sex': 'Female',
                'date_of_birth': '1998-12-10',
                'lin': 'LIN-ADA-003',
                'state_of_origin': 'Lagos',
                'lga_of_origin': 'Eti-Osa',
                'program': 'Primary (PRY)',
                'current_class': '',
                'phone_number': '08000000001',
                'religion': 'Christianity',
                'email': 'ada2@example.com',
                'physically_challenged': '',
            },
            follow=True,
        )

        self.assertContains(response, 'A student with this profile already exists.')

    def test_duplicate_teacher_creation_shows_error_message(self):
        self.client.post(
            reverse('teachers'),
            {
                'first_name': 'Grace',
                'last_name': 'Hopper',
                'other_name': '',
                'staff_type': 'Teaching',
                'birth_month': '12',
                'birth_day': '9',
                'state_of_origin': 'Kwara',
                'lga_of_origin': 'Ilorin East',
                'phone_number': '08011111111',
                'email': 'grace@example.com',
                'qualification_school': ['School A'],
                'qualification': ['BSc'],
                'qualification_year': ['2020'],
                'qualification_highest': ['1'],
            },
            follow=True,
        )

        response = self.client.post(
            reverse('teachers'),
            {
                'first_name': 'Grace',
                'last_name': 'Hopper',
                'other_name': '',
                'staff_type': 'Teaching',
                'birth_month': '12',
                'birth_day': '9',
                'state_of_origin': 'Kwara',
                'lga_of_origin': 'Ilorin East',
                'phone_number': '08022222222',
                'email': 'grace@example.com',
                'qualification_school': ['School B'],
                'qualification': ['MSc'],
                'qualification_year': ['2024'],
                'qualification_highest': ['1'],
            },
            follow=True,
        )

        self.assertContains(response, 'A teacher with this email already exists.')

    def test_manage_classes_terminal_clears_next_class_and_displays_graduating(self):
        cls_from = ClassRoom.objects.create(name='Primary 5', section='Primary', level_number=5)
        cls_to = ClassRoom.objects.create(name='Primary 6', section='Primary', level_number=6)
        cls_from.next_class = cls_to
        cls_from.save()

        response = self.client.post(reverse('manage_classes'), {
            'classroom_id': cls_from.pk,
            'is_terminal': '1',
            'next_class': str(cls_to.pk),
        }, follow=True)

        self.assertEqual(response.status_code, 200)
        cls_from.refresh_from_db()
        self.assertTrue(cls_from.is_terminal)
        self.assertIsNone(cls_from.next_class)
        self.assertContains(response, 'Graduating (Terminal)')

    def test_session_rollover_readiness_strictly_checks_all_classrooms(self):
        c1 = ClassRoom.objects.create(name='Basic 1', section='Primary', level_number=1)
        c2 = ClassRoom.objects.create(name='Basic 2', section='Primary', level_number=2, is_terminal=True)
        c1.next_class = c2
        c1.save()

        response = self.client.get(reverse('session_rollover'))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.context['all_configured'])

        c3 = ClassRoom.objects.create(name='Basic 3', section='Primary', level_number=3)
        response = self.client.get(reverse('session_rollover'))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context['all_configured'])

    def test_session_rollover_counts_and_button_enable_state(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        term = AcademicTerm.objects.create(session=session, term_name='Third Term', is_active=True)
        c1 = ClassRoom.objects.create(name='Primary 1', section='Primary', level_number=1)
        c2 = ClassRoom.objects.create(name='Primary 2', section='Primary', level_number=2, is_terminal=True)
        c1.next_class = c2
        c1.save()

        s1 = Student.objects.create(first_name='A', last_name='One', sex='Male', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=c1, status='Active')
        s2 = Student.objects.create(first_name='B', last_name='Two', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=c2, status='Active')
        s3 = Student.objects.create(first_name='C', last_name='Three', sex='Male', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=c1, status='Active')

        StudentTermRecord.objects.create(student=s1, term=term, promotion_status='Promoted')
        StudentTermRecord.objects.create(student=s2, term=term, promotion_status='Promoted')
        StudentTermRecord.objects.create(student=s3, term=term, promotion_status='Repeated')

        response = self.client.get(reverse('session_rollover'), {'session_id': session.pk})
        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['promoted_count'], 1)
        self.assertEqual(response.context['graduating_count'], 1)
        self.assertEqual(response.context['repeated_count'], 1)
        self.assertTrue(response.context['all_configured'])
        self.assertNotContains(response, 'disabled class="rounded-xl bg-gradient-to-r from-blue-600 to-indigo-600')

    def test_session_rollover_requires_third_term_records(self):
        session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        classroom = ClassRoom.objects.create(name='Primary 1', section='Primary', level_number=1, is_terminal=True)

        response = self.client.get(reverse('session_rollover'), {'session_id': session.pk})

        self.assertFalse(response.context['has_third_term_records'])
        self.assertContains(response, 'Session rollover is only available at the end of the Third Term.')
        self.assertContains(response, 'disabled class="rounded-xl bg-gradient-to-r from-blue-600 to-indigo-600')

        response = self.client.post(
            reverse('session_rollover'),
            {'action': 'execute_rollover', 'session_id': session.pk},
            follow=True,
        )

        session.refresh_from_db()
        self.assertFalse(session.rollover_completed)
        self.assertContains(response, 'Session rollover is only available at the end of the Third Term.')

    def test_session_rollover_moves_students_and_enrolls_them_in_next_session_first_term(self):
        closing_session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        next_session = AcademicSession.objects.create(name='2027/2028')
        closing_term = AcademicTerm.objects.create(session=closing_session, term_name='Third Term')
        first_term = AcademicTerm.objects.create(session=next_session, term_name='First Term')
        current_class = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        next_class = ClassRoom.objects.create(name='Primary 6', section='Primary', level_number=6)
        current_class.next_class = next_class
        current_class.save()
        student = Student.objects.create(first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=current_class, status='Active')
        StudentTermRecord.objects.create(student=student, term=closing_term, promotion_status='Promoted')

        response = self.client.post(reverse('session_rollover'), {'action': 'execute_rollover', 'session_id': closing_session.pk}, follow=True)

        student.refresh_from_db()
        closing_session.refresh_from_db()
        self.assertRedirects(response, f"{reverse('session_rollover')}?session_id={closing_session.pk}")
        self.assertEqual(student.current_class, next_class)
        self.assertTrue(TermEnrollment.objects.filter(student=student, term=first_term, classroom=student.current_class).exists())
        self.assertTrue(closing_session.rollover_completed)
        self.assertTrue(response.context['is_rolled_over'])
        self.assertContains(response, 'Session rollover executed successfully. Students have been migrated.')
        self.assertContains(response, 'Rollover Completed')
        self.assertContains(response, 'Revert Rollover (Reset)')

        response = self.client.post(reverse('session_rollover'), {'action': 'revert_rollover', 'session_id': closing_session.pk}, follow=True)

        student.refresh_from_db()
        closing_session.refresh_from_db()
        self.assertRedirects(response, f"{reverse('session_rollover')}?session_id={closing_session.pk}")
        self.assertEqual(student.current_class, current_class)
        self.assertEqual(student.status, 'Active')
        self.assertFalse(TermEnrollment.objects.filter(student=student, term=first_term).exists())
        self.assertFalse(closing_session.rollover_completed)
        self.assertFalse(response.context['is_rolled_over'])
        self.assertContains(response, 'Rollover successfully reverted for testing.')

    def test_session_rollover_updates_an_existing_first_term_enrollment(self):
        closing_session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        next_session = AcademicSession.objects.create(name='2027/2028')
        closing_term = AcademicTerm.objects.create(session=closing_session, term_name='Third Term')
        first_term = AcademicTerm.objects.create(session=next_session, term_name='First Term')
        current_class = ClassRoom.objects.create(name='Primary 4', section='Primary', level_number=4)
        next_class = ClassRoom.objects.create(name='Primary 6', section='Primary', level_number=6)
        current_class.next_class = next_class
        current_class.save()
        student = Student.objects.create(first_name='Ada', last_name='Lovelace', sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos', lga_of_origin='Ikeja', program='Primary (PRY)', current_class=current_class, status='Active')
        StudentTermRecord.objects.create(student=student, term=closing_term, promotion_status='Promoted')
        enrollment = TermEnrollment.objects.create(student=student, term=first_term, classroom=current_class)

        self.client.post(reverse('session_rollover'), {'action': 'execute_rollover', 'session_id': closing_session.pk})

        student.refresh_from_db()
        enrollment.refresh_from_db()
        self.assertEqual(enrollment.classroom, student.current_class)

        self.client.post(reverse('session_rollover'), {'action': 'revert_rollover', 'session_id': closing_session.pk})

        enrollment.refresh_from_db()
        self.assertEqual(enrollment.classroom, current_class)





class PushNotificationSubscriptionTests(TestCase):
    def test_push_subscription_endpoint_accepts_form_encoded_payloads(self):
        user = get_user_model().objects.create_user(username='push-user', password='pass123')
        client = self.client_class()
        client.force_login(user)

        response = client.post(reverse('register_push_subscription'), {
            'endpoint': 'https://example.com/push',
            'p256dh': 'test-p256dh',
            'auth': 'test-auth',
        })

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['success'])
        self.assertEqual(user.push_subscriptions.count(), 1)

    def test_push_unsubscribe_endpoint_accepts_form_encoded_payloads(self):
        user = get_user_model().objects.create_user(username='push-user-remove', password='pass123')
        client = self.client_class()
        client.force_login(user)
        user.push_subscriptions.create(
            endpoint='https://example.com/push',
            p256dh='test-p256dh',
            auth='test-auth',
        )

        response = client.post(reverse('unregister_push_subscription'), {
            'endpoint': 'https://example.com/push',
        })

        self.assertEqual(response.status_code, 200)
        self.assertTrue(response.json()['success'])
        self.assertEqual(user.push_subscriptions.count(), 0)


class AttendanceSessionWorkflowTests(TestCase):
    def setUp(self):
        self.user = get_user_model().objects.create_user(
            username='attendance-admin', password='pass123', is_staff=True,
        )
        AccountProfile.objects.create(user=self.user, role='admin')
        self.client.force_login(self.user)
        self.session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        self.term = AcademicTerm.objects.create(
            session=self.session, term_name='First Term', is_active=True,
        )
        self.classroom = ClassRoom.objects.create(
            name='Primary 1', section='Primary', level_number=1,
        )
        self.student = Student.objects.create(
            first_name='Ada', last_name='Lovelace', sex='Female',
            date_of_birth='2015-01-01', state_of_origin='Lagos',
            lga_of_origin='Ikeja', program='Primary (PRY)',
            current_class=self.classroom,
        )
        self.week_start = timezone.localdate() - datetime.timedelta(days=timezone.localdate().weekday())
        self.week = AcademicWeek.objects.create(
            term=self.term, week_number=1, start_date=self.week_start,
            end_date=self.week_start + datetime.timedelta(days=4),
        )

    def test_attendance_defaults_to_current_week_and_today_without_reload_partial(self):
        response = self.client.get(reverse('attendance'))

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.context['selected_week'], self.week)
        self.assertEqual(response.context['selected_day'], min(timezone.localdate().weekday(), 4))

        partial = self.client.get(
            reverse('attendance'),
            {
                'classroom': self.classroom.pk,
                'week': self.week.pk,
                'day': timezone.localdate().weekday(),
                'admin_edit_mode': '1',
            },
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertTemplateUsed(partial, 'portal/partials/attendance_register.html')
        self.assertNotContains(partial, '<html')
        self.assertContains(partial, 'Weekly attendance')
        self.assertContains(partial, 'Monday')
        self.assertContains(partial, 'Friday')
        self.assertContains(partial, 'data-attendance-period="morning"')
        self.assertContains(partial, 'value="Present" checked')
        self.assertNotContains(partial, 'data-mark-all=')
        self.assertContains(partial, 'attendance-student-sticky sticky left-0 z-20')
        self.assertContains(partial, 'w-[116px] min-w-[116px] max-w-[116px]')
        self.assertContains(partial, 'whitespace-normal break-words')
        self.assertNotContains(partial, self.student.student_id)
        self.assertContains(response, 'id="attendance-filter-modal"')
        self.assertContains(response, 'id="unsavedAttendanceModal"')
        self.assertNotContains(response, 'window.confirm(')
        self.assertContains(response, '.attendance-modal-panel { opacity: 0; transform:')
        self.assertContains(response, 'id="attendance-week"')
        self.assertContains(response, "window.showToast('Attendance could not be updated. Check your connection and try again.', 'error')")
        self.assertNotContains(response, "region.prepend(message)")
        self.assertContains(response, 'data-period-spinner')
        self.assertContains(response, '[data-attendance-period][data-loading="true"] [data-period-spinner]')
        self.assertContains(response, '@keyframes attendance-period-spin')
        self.assertContains(response, 'transition: opacity 220ms ease, transform 220ms ease')
        self.assertContains(response, 'region.setAttribute(\'aria-busy\', \'true\')')
        self.assertContains(response, 'id="attendance-register-content"')
        self.assertContains(response, "registerContent.innerHTML = markup")
        self.assertContains(response, "periodButton.dataset.loading = 'true'")
        self.assertContains(response, 'id="attendance-filter-form" method="get" novalidate')
        self.assertContains(response, "filterForm.addEventListener('change', event => {")
        self.assertContains(response, "if (filterForm.isConnected) filterForm.requestSubmit();")
        self.assertContains(response, 'Please select a ${label} before loading the register.')
        self.assertContains(response, 'data-register-load-spinner')
        self.assertContains(response, 'Loading register…')
        self.assertContains(response, '#globalToastContainer { z-index: 12001; }')

    def test_admin_attendance_is_read_only_until_editing_is_enabled(self):
        filters = {
            'classroom': self.classroom.pk,
            'week': self.week.pk,
            'day': min(timezone.localdate().weekday(), 4),
        }
        response = self.client.get(reverse('attendance'), filters)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context['admin_edit_mode'])
        self.assertContains(response, 'View only')
        self.assertContains(response, 'data-enable-attendance-editing')
        self.assertContains(response, 'disabled aria-disabled="true"')
        self.assertNotContains(response, f'name="status_{self.student.pk}_')

        filters['admin_edit_mode'] = '1'
        editable = self.client.get(
            reverse('attendance'),
            filters,
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertTrue(editable.context['admin_edit_mode'])
        self.assertContains(editable, 'Admin editing enabled')
        self.assertContains(editable, f'name="status_{self.student.pk}_')
        self.assertNotContains(editable, 'data-enable-attendance-editing')

    def test_attendance_morning_and_afternoon_are_separate_and_binary(self):
        attendance_day = timezone.localdate().weekday()
        base_payload = {
            'action': 'save_attendance',
            'session': self.session.pk,
            'term': self.term.pk,
            'classroom': self.classroom.pk,
            'week': self.week.pk,
            'day': attendance_day,
            f'status_{self.student.pk}': 'Present',
        }

        for period, status in (('morning', 'Present'), ('afternoon', 'Absent')):
            payload = {**base_payload, 'period': period, f'status_{self.student.pk}': status}
            response = self.client.post(
                reverse('attendance'), payload,
                HTTP_X_REQUESTED_WITH='XMLHttpRequest',
            )
            self.assertEqual(response.status_code, 200)

        self.assertEqual(
            Attendance.objects.filter(student=self.student, date=timezone.localdate()).count(),
            2,
        )
        self.assertEqual(
            Attendance.objects.get(student=self.student, period='afternoon').status,
            'Absent',
        )

    def test_weekly_register_saves_multiple_days_in_one_request(self):
        response = self.client.post(
            reverse('attendance'),
            {
                'action': 'save_attendance',
                'session': self.session.pk,
                'term': self.term.pk,
                'classroom': self.classroom.pk,
                'week': self.week.pk,
                'day': timezone.localdate().weekday(),
                'period': 'morning',
                f'status_{self.student.pk}_0': 'Present',
                f'status_{self.student.pk}_1': 'Absent',
            },
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'attendance saved for 2 school day(s)')
        monday = Attendance.objects.get(student=self.student, date=self.week_start, period='morning')
        tuesday = Attendance.objects.get(
            student=self.student,
            date=self.week_start + datetime.timedelta(days=1),
            period='morning',
        )
        self.assertEqual(monday.status, 'Present')
        self.assertEqual(tuesday.status, 'Absent')

    def test_attendance_requires_an_explicit_status_for_every_student(self):
        response = self.client.post(
            reverse('attendance'),
            {
                'action': 'save_attendance',
                'session': self.session.pk,
                'term': self.term.pk,
                'classroom': self.classroom.pk,
                'week': self.week.pk,
                'day': timezone.localdate().weekday(),
                'period': 'morning',
            },
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Choose attendance for at least one school day before saving.')
        self.assertFalse(Attendance.objects.filter(student=self.student).exists())

    def test_teacher_cannot_change_a_finalized_day_but_admin_can(self):
        register = AttendanceRegister.objects.create(
            classroom=self.classroom, session=self.session, date=self.week_start,
        )
        record = Attendance.objects.create(
            register=register, student=self.student, classroom=self.classroom,
            session=self.session, date=self.week_start, period='morning', status='Present',
        )

        teacher_user = get_user_model().objects.create_user(username='attendance-teacher', password='pass123')
        AccountProfile.objects.create(user=teacher_user, role='teacher')
        teacher = Teacher.objects.create(
            first_name='Taylor', last_name='Teacher', staff_type='Teaching',
            phone_number='08055551234', email='attendance-teacher@example.com',
            user=teacher_user,
        )
        teacher.assigned_class.add(self.classroom)
        self.client.force_login(teacher_user)

        payload = {
            'action': 'save_attendance',
            'session': self.session.pk,
            'term': self.term.pk,
            'classroom': self.classroom.pk,
            'week': self.week.pk,
            'day': 0,
            'period': 'morning',
            f'status_{self.student.pk}_0': 'Absent',
        }
        response = self.client.post(
            reverse('attendance'), payload,
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertContains(response, 'already finalized and can only be changed by an admin')
        record.refresh_from_db()
        self.assertEqual(record.status, 'Present')
        teacher_register = self.client.get(
            reverse('attendance'),
            {'classroom': self.classroom.pk, 'week': self.week.pk, 'day': 0},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )
        self.assertContains(teacher_register, 'title="Present"')
        self.assertNotContains(teacher_register, f'name="status_{self.student.pk}_0"')

        self.client.force_login(self.user)
        response = self.client.post(
            reverse('attendance'), payload,
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertContains(response, 'attendance saved for 1 school day(s)')
        record.refresh_from_db()
        self.assertEqual(record.status, 'Absent')

    def test_future_school_day_is_disabled_and_cannot_be_saved(self):
        today = timezone.localdate()
        if today.weekday() >= 4:
            self.skipTest('The current school week has no future weekdays to verify.')
        future_day = today.weekday() + 1
        response = self.client.get(
            reverse('attendance'),
            {'classroom': self.classroom.pk, 'week': self.week.pk, 'day': future_day},
        )
        self.assertContains(response, 'Upcoming')

        response = self.client.post(reverse('attendance'), {
            'action': 'save_attendance',
            'session': self.session.pk,
            'term': self.term.pk,
            'classroom': self.classroom.pk,
            'week': self.week.pk,
            'day': future_day,
            'period': 'morning',
            f'status_{self.student.pk}': 'Present',
        })
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Attendance.objects.filter(student=self.student).exists())


class DashboardStudentSearchTests(TestCase):
    def test_admin_app_more_matches_control_center_dropdowns(self):
        user = get_user_model().objects.create_user(
            username='navigation-admin', password='pass123', is_staff=True,
        )
        AccountProfile.objects.create(user=user, role='admin')
        self.client.force_login(user)

        response = self.client.get(reverse('dashboard'))
        content = response.content.decode()
        app_drawer = content.split('id="app-more-drawer"', 1)[1].split('id="staff-more-drawer"', 1)[0]

        menu_ids = (
            'app-academics-menu', 'app-finance-menu', 'app-payroll-menu',
            'app-admissions-menu', 'app-students-menu', 'app-staff-menu',
            'app-parents-menu', 'app-cbt-menu', 'app-results-menu',
            'app-messaging-menu',
        )
        menu_positions = [app_drawer.index(f'id="{menu_id}"') for menu_id in menu_ids]
        self.assertEqual(menu_positions, sorted(menu_positions))
        self.assertEqual(app_drawer.count('class="app-command-section"'), len(menu_ids))
        self.assertEqual(app_drawer.count('class="app-command-link'), 38)

        for label in (
            'Academics', 'Bursary &amp; Finance', 'HR &amp; Payroll',
            'Admissions Hub', 'Student Manager', 'Staff Manager',
            'Parents Manager', 'CBT Manager', 'Results', 'Messaging',
            'Academic Calendar', 'Term Enrollment', 'Student Class Allocation',
            'Daily Attendance', 'Class Subjects', 'Class Management',
            'Fee Structures', 'Book List', 'Student Ledgers',
            'Payment History', 'Defaulters List', 'Character &amp; Skills',
            'Automated Comments', 'CBT Results', 'Payroll History / Payslips',
        ):
            self.assertIn(label, app_drawer)

        for obsolete_heading in ('Academic Setup', 'User Operations', '>Finance<', '>System<'):
            self.assertNotIn(obsolete_heading, app_drawer)

    def test_dashboard_search_returns_matching_student_rows_only(self):
        user = get_user_model().objects.create_user(
            username='dashboard-admin', password='pass123', is_staff=True,
        )
        AccountProfile.objects.create(user=user, role='admin')
        classroom = ClassRoom.objects.create(name='Primary 1', section='Primary', level_number=1)
        Student.objects.create(
            first_name='Ada', last_name='Lovelace', student_id='FLA-SEARCH-1',
            sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos',
            lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom,
        )
        Student.objects.create(
            first_name='Grace', last_name='Hopper', student_id='FLA-SEARCH-2',
            sex='Female', date_of_birth='2015-01-01', state_of_origin='Lagos',
            lga_of_origin='Ikeja', program='Primary (PRY)', current_class=classroom,
        )
        self.client.force_login(user)

        response = self.client.get(
            reverse('dashboard'), {'q': 'Ada'},
            HTTP_X_REQUESTED_WITH='XMLHttpRequest',
        )

        self.assertEqual(response.status_code, 200)
        self.assertTemplateUsed(response, 'portal/partials/dashboard_student_rows.html')
        self.assertContains(response, 'FLA-SEARCH-1')
        self.assertNotContains(response, 'FLA-SEARCH-2')


class ResultCbtScoreModeTests(TestCase):
    def setUp(self):
        self.admin = get_user_model().objects.create_superuser(
            username='result-mode-admin',
            email='result-mode-admin@example.com',
            password='pass123',
        )
        self.session = AcademicSession.objects.create(name='2026/2027', is_active=True)
        self.term = AcademicTerm.objects.create(
            session=self.session, term_name='First Term', is_active=True,
        )
        self.classroom = ClassRoom.objects.create(
            name='Primary 4', section='Primary', level_number=4,
        )
        self.subject = Subject.objects.create(name='English')
        ClassRoomSubject.objects.create(class_room=self.classroom, subject=self.subject)
        self.student = Student.objects.create(
            first_name='Ada', last_name='Lovelace', sex='Female',
            date_of_birth='2015-01-01', state_of_origin='Lagos',
            lga_of_origin='Ikeja', program='Primary (PRY)',
            current_class=self.classroom, status='Active',
        )
        TermEnrollment.objects.create(
            student=self.student, term=self.term, classroom=self.classroom,
        )
        self.client.force_login(self.admin)
        self.filters = {
            'session': self.session.pk,
            'term': self.term.pk,
            'classroom': self.classroom.pk,
        }

    def test_primary_four_starts_in_manual_mode_and_accepts_exam_score_out_of_70(self):
        response = self.client.get(reverse('results_uploads'), self.filters)

        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context['cbt_enabled'])
        self.assertContains(response, 'name="manual_exam_')
        self.assertContains(response, 'Activate CBT scoring')
        self.assertContains(response, 'Exam / 70')

        response = self.client.post(reverse('results_uploads'), {
            **self.filters,
            f'ca_{self.student.pk}_{self.subject.pk}': '22.5',
            f'manual_exam_{self.student.pk}_{self.subject.pk}': '69.5',
        })

        result = SubjectResult.objects.get(
            student=self.student, term=self.term, subject=self.subject,
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(result.manual_exam_score, Decimal('69.50'))
        self.assertEqual(result.exam_total, Decimal('69.50'))
        self.assertEqual(result.total, Decimal('92.00'))

    def test_kg_and_nursery_use_test_40_and_exam_60(self):
        for section, class_name, first_name in (
            ('KG', 'KG 1', 'Grace'),
            ('Nursery', 'Nursery 1', 'Katherine'),
        ):
            with self.subTest(section=section):
                classroom = ClassRoom.objects.create(
                    name=class_name, section=section, level_number=1,
                )
                ClassRoomSubject.objects.create(
                    class_room=classroom, subject=self.subject,
                )
                student = Student.objects.create(
                    first_name=first_name, last_name='Student', sex='Female',
                    date_of_birth='2021-01-01', state_of_origin='Lagos',
                    lga_of_origin='Ikeja', program='Kindergarten (KG)',
                    current_class=classroom, status='Active',
                )
                TermEnrollment.objects.create(
                    student=student, term=self.term, classroom=classroom,
                )

                direct_result = SubjectResult.objects.create(
                    student=student,
                    term=self.term,
                    subject=self.subject,
                    continuous_assessment=45,
                    manual_exam_score=65,
                )
                self.assertEqual(direct_result.continuous_assessment, Decimal('40.00'))
                self.assertEqual(direct_result.exam_total, Decimal('60.00'))
                self.assertEqual(direct_result.total, Decimal('100.00'))

                filters = {
                    'session': self.session.pk,
                    'term': self.term.pk,
                    'classroom': classroom.pk,
                }
                response = self.client.get(reverse('results_uploads'), filters)
                self.assertEqual(response.status_code, 200)
                self.assertContains(response, 'Test / 40 | Exam / 60')
                self.assertContains(response, 'max="40"')
                self.assertContains(response, 'max="60"')

                response = self.client.post(reverse('results_uploads'), {
                    **filters,
                    f'ca_{student.pk}_{self.subject.pk}': '38',
                    f'manual_exam_{student.pk}_{self.subject.pk}': '55',
                })
                self.assertEqual(response.status_code, 302)
                result = SubjectResult.objects.get(
                    student=student, term=self.term, subject=self.subject,
                )
                self.assertEqual(result.continuous_assessment, Decimal('38.00'))
                self.assertEqual(result.manual_exam_score, Decimal('55.00'))
                self.assertEqual(result.total, Decimal('93.00'))

    def test_early_year_preview_labels_test_and_exam_weighting(self):
        classroom = ClassRoom.objects.create(
            name='Nursery 2', section='Nursery', level_number=2,
        )
        student = Student.objects.create(
            first_name='Lydia', last_name='Student', sex='Female',
            date_of_birth='2021-01-01', state_of_origin='Lagos',
            lga_of_origin='Ikeja', program='Nursery (NUR)',
            current_class=classroom, status='Active',
        )
        TermEnrollment.objects.create(
            student=student, term=self.term, classroom=classroom,
        )
        SubjectResult.objects.create(
            student=student,
            term=self.term,
            subject=self.subject,
            continuous_assessment=35,
            manual_exam_score=54,
        )

        response = self.client.get(reverse('preview_report_card', kwargs={
            'student_id': student.pk,
            'session_id': self.session.pk,
            'term_id': self.term.pk,
        }))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Test (40%)')
        self.assertContains(response, 'Exam (60%)')

    def test_individual_kg_result_entry_accepts_40_plus_60(self):
        classroom = ClassRoom.objects.create(
            name='KG 2', section='KG', level_number=2,
        )
        ClassRoomSubject.objects.create(
            class_room=classroom, subject=self.subject,
        )
        student = Student.objects.create(
            first_name='Alan', last_name='Student', sex='Male',
            date_of_birth='2021-01-01', state_of_origin='Lagos',
            lga_of_origin='Ikeja', program='Kindergarten (KG)',
            current_class=classroom, status='Active',
        )
        TermEnrollment.objects.create(
            student=student, term=self.term, classroom=classroom,
        )
        teacher_user = get_user_model().objects.create_user(
            username='early-years-teacher', password='pass123',
        )
        AccountProfile.objects.create(user=teacher_user, role='teacher')
        teacher = Teacher.objects.create(
            first_name='Early', last_name='Teacher', staff_type='Teaching',
            phone_number='08055551235', email='early-years-teacher@example.com',
            user=teacher_user,
        )
        teacher.assigned_class.add(classroom)
        self.client.force_login(teacher_user)

        response = self.client.get(reverse('result_entry', args=[student.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Test / 40')
        self.assertContains(response, 'Exam / 60')

        response = self.client.post(reverse('result_entry', args=[student.pk]), {
            f'ca_{self.subject.pk}': '40',
            f'theory_{self.subject.pk}': '60',
        })

        result = SubjectResult.objects.get(
            student=student, term=self.term, subject=self.subject,
        )
        self.assertEqual(response.status_code, 302)
        self.assertEqual(result.continuous_assessment, Decimal('40.00'))
        self.assertEqual(result.manual_exam_score, Decimal('60.00'))
        self.assertEqual(result.total, Decimal('100.00'))

    def test_admin_can_switch_modes_per_class_and_term_without_losing_manual_score(self):
        exam = CBTExam.objects.create(
            subject=self.subject,
            classroom=self.classroom,
            term=self.term,
            start_time=timezone.now(),
            end_time=timezone.now() + datetime.timedelta(hours=1),
        )
        CBTQuestion.objects.create(
            exam=exam,
            question_text='Question',
            option_a='A',
            option_b='B',
            option_c='C',
            option_d='D',
            correct_answer='A',
        )
        CBTAttempt.objects.create(
            exam=exam,
            student=self.student,
            status='submitted',
            score=1,
            submitted_at=timezone.now(),
        )
        result = SubjectResult.objects.create(
            student=self.student,
            term=self.term,
            subject=self.subject,
            continuous_assessment=20,
            cbt_obj=15,
            theory=10,
            manual_exam_score=64,
        )
        result.save(use_cbt_scores=False)
        other_class = ClassRoom.objects.create(
            name='Primary 6', section='Primary', level_number=6,
        )

        response = self.client.post(reverse('results_uploads'), {
            **self.filters,
            'action': 'toggle_cbt_mode',
        })

        self.assertEqual(response.status_code, 302)
        status = ClassResultStatus.objects.get(classroom=self.classroom, term=self.term)
        result.refresh_from_db()
        self.assertTrue(status.use_cbt_scores)
        self.assertEqual(result.cbt_obj, Decimal('30.00'))
        self.assertEqual(result.theory, Decimal('10.00'))
        self.assertEqual(result.exam_total, Decimal('40.00'))
        self.assertEqual(result.total, Decimal('60.00'))
        self.assertEqual(result.manual_exam_score, Decimal('64.00'))
        self.assertFalse(ClassResultStatus.objects.filter(classroom=other_class, term=self.term).exists())

        self.client.post(reverse('results_uploads'), {
            **self.filters,
            'action': 'toggle_cbt_mode',
        })

        result.refresh_from_db()
        status.refresh_from_db()
        self.assertFalse(status.use_cbt_scores)
        self.assertEqual(result.exam_total, Decimal('64.00'))
        self.assertEqual(result.total, Decimal('84.00'))

    def test_teacher_cannot_toggle_cbt_mode(self):
        teacher_user = get_user_model().objects.create_user(
            username='result-mode-teacher', password='pass123',
        )
        AccountProfile.objects.create(user=teacher_user, role='teacher')
        teacher = Teacher.objects.create(
            first_name='Taylor', last_name='Teacher', staff_type='Teaching',
            phone_number='08055551234', email='result-mode-teacher@example.com',
            user=teacher_user,
        )
        teacher.assigned_class.add(self.classroom)
        self.client.force_login(teacher_user)

        response = self.client.post(reverse('results_uploads'), {
            **self.filters,
            'action': 'toggle_cbt_mode',
        })

        self.assertEqual(response.status_code, 302)
        self.assertFalse(ClassResultStatus.objects.filter(
            classroom=self.classroom, term=self.term,
        ).exists())
