from django.test import Client, TestCase
from django.urls import reverse

from .models import User, UserPreferences


class AccountTests(TestCase):
    def setUp(self):
        self.client = Client(headers={'host': 'localhost', 'origin': 'http://localhost'})
        self.password = 'prueba-cuenta-local-793'
        self.user = User.objects.create_user(username='local', password=self.password)

    def test_registration_and_auth_feedback_in_spanish(self):
        register = reverse('register')
        login = reverse('login')
        self.assertContains(self.client.get(register), 'Nombre de usuario')
        invalid = self.client.post(register, {'username': 'local'})
        self.assertContains(invalid, 'Este campo es obligatorio')
        response = self.client.post(register, {
            'username': 'nueva', 'password1': self.password, 'password2': self.password,
        }, follow=True)
        self.assertContains(response, 'Cuenta creada exitosamente')
        self.assertTrue(User.objects.get(username='nueva').check_password(self.password))
        self.assertContains(self.client.post(login, {
            'username': 'nueva', 'password': self.password,
        }, follow=True), 'Sesión iniciada.')
        self.assertContains(self.client.post(reverse('logout'), follow=True), 'Sesión cerrada.')

    def test_password_change_preserves_the_session(self):
        self.client.force_login(self.user)
        new_password = 'otra-clave-local-251'
        response = self.client.post(reverse('password_change'), {
            'old_password': self.password, 'new_password1': new_password, 'new_password2': new_password,
        }, follow=True)
        self.assertContains(response, 'Contraseña actualizada.')
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password(new_password))

    def test_theme_choices_persist_for_the_signed_in_user(self):
        endpoint = reverse('save_theme')
        self.assertEqual(self.client.post(endpoint, {'theme': 'light'}).status_code, 302)
        self.client.force_login(self.user)
        other = User.objects.create_user(username='otra')
        UserPreferences.objects.create(user=other, theme='dark')
        self.assertEqual(self.client.get(endpoint).status_code, 405)
        for theme in ('dark', 'light', 'system'):
            with self.subTest(theme=theme):
                response = self.client.post(endpoint, {'theme': theme}, headers={'Accept': 'application/json'})
                self.assertEqual(response.json(), {'theme': theme})
                self.assertEqual(UserPreferences.objects.get(user=self.user).theme, theme)
                self.assertContains(self.client.get(reverse('profile')), f'data-account-theme="{theme}"')
        self.assertEqual(self.client.post(endpoint, {'theme': 'invalid'}).status_code, 400)
        self.assertEqual(UserPreferences.objects.get(user=self.user).theme, 'system')
        self.assertEqual(UserPreferences.objects.get(user=other).theme, 'dark')
        self.assertRedirects(self.client.post(endpoint, {'theme': 'light'}), reverse('account_settings'))

    def test_theme_requires_csrf(self):
        client = Client(enforce_csrf_checks=True, headers={'host': 'localhost', 'origin': 'http://localhost'})
        client.force_login(self.user)
        self.assertEqual(client.post(reverse('save_theme'), {'theme': 'dark'}).status_code, 403)
