"""Tests for ValidatedFileField and MultipleUploadedFilesField."""

from unittest import mock

from django.core.exceptions import ValidationError
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import RequestFactory, TestCase, override_settings
from django.utils.datastructures import MultiValueDict

from djangocms_form_builder.file_validation import FileValidationError
from djangocms_form_builder.forms import SimpleFrontendForm
from djangocms_form_builder.upload_form_fields import (
    MultipleUploadedFilesField,
    ValidatedFileField,
)


def preset_accept(_uploaded_file, *, user, request, field_name):
    return None


def preset_reject(_uploaded_file, *, user, request, field_name):
    raise FileValidationError("no")


class ValidatedFileFieldTests(TestCase):
    @override_settings(
        DJANGOCMS_FORM_BUILDER_FILE_VALIDATION_PRESETS={
            "ok": {"label": "OK", "validate": f"{__name__}.preset_accept"},
        }
    )
    def test_clean_with_preset(self):
        f = SimpleUploadedFile("a.txt", b"x", content_type="text/plain")
        field = ValidatedFileField(
            preset_keys=["ok"],
            field_name="f",
            required=False,
        )
        self.assertEqual(field.clean(f), f)

    @override_settings(
        DJANGOCMS_FORM_BUILDER_FILE_VALIDATION_PRESETS={
            "ext": {
                "label": "PDF/DOC",
                "validate": f"{__name__}.preset_accept",
                "accept_extensions": [".pdf", "doc"],
            },
        }
    )
    def test_widget_sets_accept_from_extension_preset(self):
        field = ValidatedFileField(
            preset_keys=["ext"],
            field_name="f",
            required=False,
        )
        self.assertEqual(field.widget.attrs["accept"], ".doc,.pdf")

    @override_settings(
        DJANGOCMS_FORM_BUILDER_FILE_VALIDATION_PRESETS={
            "narrow": {
                "label": "PDF only",
                "validate": f"{__name__}.preset_accept",
                "accept_extensions": [".pdf"],
            },
            "wide": {
                "label": "PDF or DOC",
                "validate": f"{__name__}.preset_accept",
                "accept_extensions": [".pdf", ".doc"],
            },
        }
    )
    def test_widget_accept_intersects_multiple_extension_presets(self):
        field = ValidatedFileField(
            preset_keys=["wide", "narrow"],
            field_name="f",
            required=False,
        )
        self.assertEqual(field.widget.attrs["accept"], ".pdf")


class StalePresetKeyTests(TestCase):
    @override_settings(DJANGOCMS_FORM_BUILDER_FILE_VALIDATION_PRESETS={})
    def test_validated_file_field_rejects_unknown_preset_key(self):
        field = ValidatedFileField(
            preset_keys=["removed"],
            field_name="attachment",
            required=False,
        )
        uploaded = SimpleUploadedFile("a.txt", b"x", content_type="text/plain")
        with self.assertRaises(ValidationError) as ctx:
            field.clean(uploaded)
        self.assertEqual(ctx.exception.code, "preset_misconfigured")

    @override_settings(DJANGOCMS_FORM_BUILDER_FILE_VALIDATION_PRESETS={})
    def test_multiple_uploaded_files_field_rejects_unknown_preset_key(self):
        field = MultipleUploadedFilesField(
            preset_keys=["removed"],
            max_files=2,
            field_name="attachments",
            required=False,
        )
        files = [
            SimpleUploadedFile("a.txt", b"x"),
            SimpleUploadedFile("b.txt", b"y"),
        ]
        with self.assertRaises(ValidationError) as ctx:
            field.clean(files)
        self.assertEqual(ctx.exception.code, "preset_misconfigured")

    @override_settings(DJANGOCMS_FORM_BUILDER_FILE_VALIDATION_PRESETS={})
    def test_simple_frontend_form_surfaces_stale_preset_as_field_error(self):
        class UploadForm(SimpleFrontendForm):
            attachment = ValidatedFileField(
                preset_keys=["removed"],
                field_name="attachment",
                required=True,
            )

            class Meta:
                options = {"login_required": False}

        request = RequestFactory().post("/")
        request.user = None
        form = UploadForm(
            data={},
            files=MultiValueDict({"attachment": [SimpleUploadedFile("a.txt", b"x")]}),
            request=request,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("attachment", form.errors)


class MultipleUploadedFilesFieldTests(TestCase):
    def test_clean_optional_allows_empty(self):
        field = MultipleUploadedFilesField(
            preset_keys=[],
            max_files=2,
            field_name="f",
            required=False,
        )
        self.assertEqual(field.clean(None), [])
        self.assertEqual(field.clean([]), [])

    def test_clean_required_rejects_empty(self):
        field = MultipleUploadedFilesField(
            preset_keys=[],
            max_files=2,
            field_name="f",
            required=True,
        )
        required_message = str(field.error_messages["required"])
        with self.assertRaisesMessage(ValidationError, required_message):
            field.clean(None)
        with self.assertRaisesMessage(ValidationError, required_message):
            field.clean([])

    @override_settings(
        DJANGOCMS_FORM_BUILDER_FILE_VALIDATION_PRESETS={
            "ok": {"label": "OK", "validate": f"{__name__}.preset_accept"},
        }
    )
    def test_clean_validates_each_file(self):
        a = SimpleUploadedFile("a.txt", b"x", content_type="text/plain")
        b = SimpleUploadedFile("b.txt", b"y", content_type="text/plain")
        field = MultipleUploadedFilesField(
            preset_keys=["ok"],
            max_files=2,
            field_name="f",
            required=True,
        )
        out = field.clean([a, b])
        self.assertEqual(len(out), 2)

    def test_clean_rejects_too_many_files(self):
        field = MultipleUploadedFilesField(
            preset_keys=[],
            max_files=1,
            field_name="f",
            required=False,
        )
        files = [
            SimpleUploadedFile("a.txt", b"x"),
            SimpleUploadedFile("b.txt", b"y"),
        ]
        with self.assertRaises(ValidationError) as ctx:
            field.clean(files)
        self.assertEqual(ctx.exception.code, "too_many_files")

    def test_clean_rejects_empty_file(self):
        field = MultipleUploadedFilesField(
            preset_keys=[],
            max_files=2,
            field_name="f",
            required=False,
        )
        empty = SimpleUploadedFile("empty.txt", b"", content_type="text/plain")
        with self.assertRaises(ValidationError):
            field.clean([empty])

    @override_settings(
        DJANGOCMS_FORM_BUILDER_FILE_VALIDATION_PRESETS={
            "ext": {
                "label": "PDF",
                "validate": f"{__name__}.preset_accept",
                "accept_extensions": [".pdf"],
            },
        }
    )
    def test_multi_widget_sets_accept(self):
        field = MultipleUploadedFilesField(
            preset_keys=["ext"],
            max_files=2,
            field_name="f",
            required=False,
        )
        self.assertEqual(field.widget.attrs.get("accept"), ".pdf")
        self.assertEqual(field.widget.attrs.get("multiple"), True)


class FormLevelUploadValidationTests(TestCase):
    @override_settings(
        DJANGOCMS_FORM_BUILDER_FILE_VALIDATION_PRESETS={
            "reject": {"label": "No", "validate": f"{__name__}.preset_reject"},
            "ok": {"label": "OK", "validate": f"{__name__}.preset_accept"},
        }
    )
    def test_simple_frontend_form_validates_file_field(self):
        class UploadForm(SimpleFrontendForm):
            attachment = ValidatedFileField(
                preset_keys=["reject"],
                field_name="attachment",
                required=True,
            )

            class Meta:
                options = {"login_required": False}

        request = RequestFactory().post("/")
        request.user = None
        form = UploadForm(
            data={},
            files=MultiValueDict({"attachment": [SimpleUploadedFile("a.txt", b"x")]}),
            request=request,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("attachment", form.errors)

    @override_settings(
        DJANGOCMS_FORM_BUILDER_FILE_VALIDATION_PRESETS={
            "reject": {"label": "No", "validate": f"{__name__}.preset_reject"},
        }
    )
    def test_simple_frontend_form_validates_multiple_file_field(self):
        class UploadForm(SimpleFrontendForm):
            attachments = MultipleUploadedFilesField(
                preset_keys=["reject"],
                max_files=2,
                field_name="attachments",
                required=False,
            )

            class Meta:
                options = {"login_required": False}

        request = RequestFactory().post("/")
        request.user = None
        files = [SimpleUploadedFile("a.txt", b"x"), SimpleUploadedFile("b.txt", b"y")]
        form = UploadForm(
            data={},
            files=MultiValueDict({"attachments": files}),
            request=request,
        )
        self.assertFalse(form.is_valid())
        self.assertIn("attachments", form.errors)


def filer_style_allow(file_name, file, owner, mime_type):
    filer_style_allow.calls.append((file_name, mime_type))


def filer_style_crash(file_name, file, owner, mime_type):
    raise RuntimeError("boom")


BUILTIN = "djangocms_form_builder.file_validation.deny_active_content"
ACTIVE = ("evil.html", "evil.HTM", "evil.xhtml", "evil.xml", "evil.xsl")
UNKNOWN = ("evil.html.zz9", "evil.svg.", "noextension")
HARMLESS = ("report.pdf", "photo.jpeg", "notes.txt", "data.csv")


class UploadValidatorTests(TestCase):
    """Every upload passes filer's validation (or the built-in one) - with or without presets."""

    def _file(
        self, name, content=b"<script>alert(1)</script>", content_type="image/png"
    ):
        # The claimed content type is a lie on purpose: it must be ignored.
        return SimpleUploadedFile(name, content, content_type=content_type)

    def _single(self, preset_keys=()):
        return ValidatedFileField(
            preset_keys=list(preset_keys), field_name="f", required=False
        )

    def _assert_policy(self):
        for name in ACTIVE + UNKNOWN:
            with self.subTest(name=name):
                with self.assertRaises(ValidationError):
                    self._single().clean(self._file(name))
        for name in HARMLESS:
            with self.subTest(name=name):
                self.assertEqual(self._single().clean(self._file(name)).name, name)

    def test_filer_validation_is_used_when_filer_is_installed(self):
        from filer.validation import validate_upload

        from djangocms_form_builder.file_validation import get_upload_validator

        self.assertIs(get_upload_validator(), validate_upload)
        self._assert_policy()

    def test_filer_sanitizes_svg(self):
        svg = (
            b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script>'
            b'<circle r="1" onload="alert(2)"/></svg>'
        )
        cleaned = self._single().clean(self._file("drawing.svg", svg))
        content = cleaned.read()
        self.assertIn(b"<circle", content)
        self.assertNotIn(b"script", content)
        self.assertNotIn(b"onload", content)
        self.assertEqual(cleaned.size, len(content))

    def test_builtin_validation_without_filer(self):
        from djangocms_form_builder import file_validation

        with mock.patch.object(
            file_validation.apps, "is_installed", side_effect=lambda app: app != "filer"
        ):
            self.assertIs(
                file_validation.get_upload_validator(),
                file_validation.deny_active_content,
            )
            self._assert_policy()
            with self.assertRaises(ValidationError):
                self._single().clean(self._file("drawing.svg"))

    def test_multiple_field_validates_each_file(self):
        field = MultipleUploadedFilesField(
            preset_keys=[], max_files=3, field_name="f", required=False
        )
        with self.assertRaises(ValidationError):
            field.clean([self._file("ok.pdf"), self._file("evil.html")])
        self.assertEqual(len(field.clean([self._file("ok.pdf")])), 1)

    @override_settings(
        DJANGOCMS_FORM_BUILDER_FILE_VALIDATION_PRESETS={
            "ok": {"label": "OK", "validate": f"{__name__}.preset_accept"},
        }
    )
    def test_preset_does_not_lift_the_validation(self):
        with self.assertRaises(ValidationError):
            self._single(["ok"]).clean(self._file("evil.html"))

    @override_settings(
        DJANGOCMS_FORM_BUILDER_FILE_UPLOAD_VALIDATOR=f"{__name__}.filer_style_allow"
    )
    def test_setting_replaces_the_validator(self):
        filer_style_allow.calls = []
        self.assertEqual(self._single().clean(self._file("a.html")).name, "a.html")
        # MIME type is guessed from the name, not taken from the client
        self.assertEqual(filer_style_allow.calls, [("a.html", "text/html")])

    @override_settings(
        DJANGOCMS_FORM_BUILDER_FILE_UPLOAD_VALIDATOR=f"{__name__}.filer_style_crash"
    )
    def test_crashing_validator_rejects_the_file(self):
        with self.assertLogs("djangocms_form_builder.file_validation", "ERROR"):
            with self.assertRaises(ValidationError):
                self._single().clean(self._file("a.pdf"))

    @override_settings(DJANGOCMS_FORM_BUILDER_FILE_UPLOAD_VALIDATOR=BUILTIN)
    def test_builtin_validator_can_be_selected_explicitly(self):
        with self.assertRaises(ValidationError):
            self._single().clean(self._file("drawing.svg"))
