import decimal
from unittest import mock

from django.contrib.admin.sites import site
from django.contrib.auth import get_user_model
from django.core.files.base import ContentFile
from django.test import RequestFactory, TestCase
from django.urls import reverse

from djangocms_form_builder.admin import FormEntryAdmin
from djangocms_form_builder.models import FormEntry


class FormEntryAdminTests(TestCase):
    def setUp(self):
        User = get_user_model()
        self.admin_user = User.objects.create_superuser(
            username="admin", email="admin@example.com", password="pass"
        )
        self.user1 = User.objects.create_user(
            username="alice", email="alice@example.com", password="pass"
        )
        self.user2 = User.objects.create_user(
            username="bob", email="bob@example.com", password="pass"
        )
        self.client.force_login(self.admin_user)
        self.factory = RequestFactory()

    def test_changelist_renders_and_lists_entries(self):
        e1 = FormEntry.objects.create(
            form_name="form-a",
            form_user=self.user1,
            entry_data={"name": "John"},
        )
        e2 = FormEntry.objects.create(
            form_name="form-b",
            form_user=self.user2,
            entry_data={"name": "Jane"},
        )

        url = reverse("admin:djangocms_form_builder_formentry_changelist")
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        # list_display includes __str__ representation and form_user
        self.assertContains(resp, str(e1))
        self.assertContains(resp, str(e2))
        self.assertContains(resp, self.user1.username)
        self.assertContains(resp, self.user2.username)

    def test_add_permission_is_denied(self):
        url = reverse("admin:djangocms_form_builder_formentry_add")
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 403)

        # No "Add" button on changelist
        cl_url = reverse("admin:djangocms_form_builder_formentry_changelist")
        cl_resp = self.client.get(cl_url)
        addlink = reverse("admin:djangocms_form_builder_formentry_add")
        self.assertNotContains(cl_resp, addlink)

    def test_change_view_shows_dynamic_fields_and_readonly(self):
        entry = FormEntry.objects.create(
            form_name="contact",
            form_user=self.user1,
            entry_data={
                "name": "John Doe",
                "tags": ["a", "b"],
                "agree": True,
                "price": decimal.Decimal("12.50"),
            },
        )

        url = reverse("admin:djangocms_form_builder_formentry_change", args=[entry.pk])
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)

        # Dynamic fields from entry_data are rendered
        self.assertContains(resp, 'name="name"')
        self.assertContains(resp, 'name="tags"')
        self.assertContains(resp, 'name="agree"')
        self.assertContains(resp, 'name="price"')

        # Readonly fields should not be editable inputs
        self.assertNotContains(resp, 'name="form_name"')
        self.assertNotContains(resp, 'name="form_user"')

    def test_change_post_updates_entangled_entry_data(self):
        entry = FormEntry.objects.create(
            form_name="contact",
            form_user=self.user1,
            entry_data={
                "name": "John Doe",
                "tags": ["a", "b"],
                "agree": False,
                "price": decimal.Decimal("12.50"),
            },
        )
        url = reverse("admin:djangocms_form_builder_formentry_change", args=[entry.pk])
        post_data = {
            "name": "Jane Roe",
            "tags": "x, y",
            "agree": "on",
            "price": "12.50",
            "_save": "Save",
        }
        resp = self.client.post(url, post_data, follow=True)
        self.assertEqual(resp.status_code, 200)

        entry.refresh_from_db()
        self.assertEqual(entry.entry_data.get("name"), "Jane Roe")
        self.assertEqual(entry.entry_data.get("tags"), ["x", "y"])
        self.assertEqual(entry.entry_data.get("agree"), True)
        self.assertEqual(entry.entry_data.get("price"), str(decimal.Decimal("12.50")))

    def test_admin_configuration_and_dynamic_form(self):
        # sanity-check admin class settings and dynamic form/fieldsets
        admin_instance = site._registry[FormEntry]
        self.assertEqual(admin_instance.date_hierarchy, "entry_created_at")
        self.assertIn("form_user", admin_instance.list_display)
        self.assertIn("entry_created_at", admin_instance.list_filter)
        self.assertIn("form_name", admin_instance.readonly_fields)

        entry = FormEntry.objects.create(
            form_name="feedback",
            form_user=self.user2,
            entry_data={
                "comment": "Nice",
                "notify": True,
                "score": 3,
            },
        )

        request = self.factory.get("/")
        form_class = admin_instance.get_form(request, obj=entry)
        self.assertTrue(issubclass(form_class, object))
        form = form_class()
        # form fields populated from entry_data
        self.assertIn("comment", form.fields)
        self.assertIn("notify", form.fields)
        self.assertIn("score", form.fields)

        # fieldsets include only str/list/tuple/bool
        fieldsets = admin_instance.get_fieldsets(request, obj=entry)
        self.assertEqual(fieldsets[0][1]["fields"], (("form_name", "form_user"),))
        data_fields = fieldsets[1][1]["fields"]
        self.assertIn("comment", data_fields)
        self.assertIn("notify", data_fields)
        self.assertIn("score", data_fields)

    def test_change_view_file_fields_are_readonly_not_entangled_inputs(self):
        entry = FormEntry.objects.create(
            form_name="upload",
            form_user=self.user1,
            entry_data={
                "title": "Hi",
                "doc": {
                    "_form_builder_file": True,
                    "url": "/media/form_uploads/a.pdf",
                    "filename": "a.pdf",
                },
                "les_fichiers": [
                    {
                        "_form_builder_file": True,
                        "url": "/media/form_uploads/x.png",
                        "filename": "x.png",
                    },
                ],
            },
        )
        url = reverse("admin:djangocms_form_builder_formentry_change", args=[entry.pk])
        resp = self.client.get(url)
        self.assertEqual(resp.status_code, 200)
        self.assertContains(resp, 'name="title"')
        self.assertNotContains(resp, 'name="doc"')
        self.assertNotContains(resp, 'name="les_fichiers"')
        # Entries without a storage name are shown, but never linked
        self.assertContains(resp, "/media/form_uploads/a.pdf")
        self.assertContains(resp, "/media/form_uploads/x.png")
        self.assertNotContains(resp, 'href="/media/form_uploads/')

    def test_change_post_preserves_file_entry_data(self):
        entry = FormEntry.objects.create(
            form_name="upload",
            form_user=self.user1,
            entry_data={
                "title": "Hi",
                "doc": {
                    "_form_builder_file": True,
                    "url": "/media/form_uploads/a.pdf",
                    "filename": "a.pdf",
                },
            },
        )
        url = reverse("admin:djangocms_form_builder_formentry_change", args=[entry.pk])
        post_data = {
            "title": "Updated",
            "_save": "Save",
        }
        resp = self.client.post(url, post_data, follow=True)
        self.assertEqual(resp.status_code, 200)
        entry.refresh_from_db()
        self.assertEqual(entry.entry_data.get("title"), "Updated")
        self.assertEqual(
            entry.entry_data.get("doc"),
            {
                "_form_builder_file": True,
                "url": "/media/form_uploads/a.pdf",
                "filename": "a.pdf",
            },
        )


class FormEntryAdminDownloadTests(TestCase):
    """Uploads are visitor content: the admin serves them as downloads only."""

    def setUp(self):
        import tempfile

        from django.core.files.storage import FileSystemStorage

        User = get_user_model()
        self.admin_user = User.objects.create_superuser(
            username="admin", email="admin@example.com", password="pass"
        )
        self.staff_user = User.objects.create_user(
            username="staff", email="staff@example.com", password="pass", is_staff=True
        )
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.storage = FileSystemStorage(location=tmp.name, base_url="/media/")
        patcher = mock.patch(
            "djangocms_form_builder.admin.FILE_FIELD_STORAGE", self.storage
        )
        patcher.start()
        self.addCleanup(patcher.stop)

        name = self.storage.save(
            "form_uploads/abc_evil.html", ContentFile(b"<script>alert(1)</script>")
        )
        self.entry = FormEntry.objects.create(
            form_name="upload",
            entry_data={
                "doc": {
                    "_form_builder_file": True,
                    "name": name,
                    "url": self.storage.url(name),
                    "filename": "evil.html",
                },
            },
        )
        self.key = FormEntryAdmin.entry_file_attr_name("doc").removeprefix(
            "entry_file_"
        )
        self.download_url = reverse(
            "admin:djangocms_form_builder_formentry_download",
            args=[self.entry.pk, self.key, 0],
        )

    def test_change_view_links_to_download_view_not_storage(self):
        self.client.force_login(self.admin_user)
        resp = self.client.get(
            reverse(
                "admin:djangocms_form_builder_formentry_change", args=[self.entry.pk]
            )
        )
        self.assertContains(resp, f'href="{self.download_url}"')
        self.assertNotContains(resp, 'href="/media/')

    def test_download_is_an_attachment_and_never_html(self):
        self.client.force_login(self.admin_user)
        resp = self.client.get(self.download_url)
        self.assertEqual(resp.status_code, 200)
        self.assertEqual(b"".join(resp.streaming_content), b"<script>alert(1)</script>")
        self.assertEqual(resp["Content-Type"], "application/octet-stream")
        self.assertIn("attachment", resp["Content-Disposition"])
        self.assertIn("evil.html", resp["Content-Disposition"])
        self.assertEqual(resp["X-Content-Type-Options"], "nosniff")
        self.assertIn("sandbox", resp["Content-Security-Policy"])

    def test_download_requires_login(self):
        resp = self.client.get(self.download_url)
        self.assertEqual(resp.status_code, 302)

    def test_download_requires_permission(self):
        self.client.force_login(self.staff_user)
        resp = self.client.get(self.download_url)
        self.assertEqual(resp.status_code, 403)

    def test_download_unknown_file_is_404(self):
        self.client.force_login(self.admin_user)
        for args in (
            [self.entry.pk, self.key, 5],
            [self.entry.pk, "bm9wZQ", 0],
            [self.entry.pk, "%%%", 0],
            [self.entry.pk + 100, self.key, 0],
        ):
            url = reverse("admin:djangocms_form_builder_formentry_download", args=args)
            self.assertEqual(self.client.get(url).status_code, 404, args)

    def test_download_missing_in_storage_is_404(self):
        self.storage.delete(self.entry.entry_data["doc"]["name"])
        self.client.force_login(self.admin_user)
        self.assertEqual(self.client.get(self.download_url).status_code, 404)
