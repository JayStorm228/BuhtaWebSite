from django.test import TestCase
from django.urls import reverse


class PublicHomePageTests(TestCase):
    def test_home_page_is_available_without_authentication(self):
        response = self.client.get(reverse("core:home"))

        self.assertEqual(response.status_code, 200)
        self.assertContains(response, "Твоя Бухта")
