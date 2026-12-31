import base64

from django.contrib import admin
from django.core.exceptions import PermissionDenied
from django.http import FileResponse, Http404
from django.urls import path, reverse
from django.utils.html import format_html, format_html_join
from django.utils.translation import gettext_lazy as _

from .models import FormEntry
from .settings import FILE_FIELD_STORAGE


@admin.register(FormEntry)
class FormEntryAdmin(admin.ModelAdmin):
    date_hierarchy = "entry_created_at"
    list_display = ("__str__", "form_user", "entry_created_at")
    list_filter = ("form_name", "form_user", "entry_created_at")
    readonly_fields = ["form_name", "form_user"]

    def has_add_permission(self, request):
        return False

    def get_form(self, request, obj=None, **kwargs):
        if obj:
            kwargs["form"] = obj.get_admin_form()
        return super().get_form(request, obj, **kwargs)

    @staticmethod
    def entry_file_attr_name(key):
        encoded = base64.urlsafe_b64encode(str(key).encode()).decode().rstrip("=")
        return f"entry_file_{encoded}"

    @staticmethod
    def entry_file_key_from_attr(name):
        encoded = name.removeprefix("entry_file_")
        padding = (-len(encoded)) % 4
        return base64.urlsafe_b64decode(encoded + "=" * padding).decode()

    def get_readonly_fields(self, request, obj=None):
        ro = list(super().get_readonly_fields(request, obj))
        if obj:
            ro.extend(
                self.entry_file_attr_name(k) for k in obj.get_file_entry_data_keys()
            )
        return ro

    def get_fieldsets(self, request, obj=None):
        if obj:
            file_fields = [
                self.entry_file_attr_name(k) for k in obj.get_file_entry_data_keys()
            ]
            fieldsets = list(obj.get_admin_fieldsets())
            if file_fields:
                fieldsets.append(
                    (
                        _("Uploaded files"),
                        {
                            "fields": tuple(file_fields),
                        },
                    ),
                )
            return fieldsets
        return super().get_fieldsets(request, obj)

    @staticmethod
    def format_entry_file_field(obj, key):
        items = FormEntry.get_file_entry_items(obj.entry_data.get(key))
        if not items:
            return "—"
        # Never link to the storage URL: the file was sent by a visitor, and
        # opening it inline on the site's origin would run it with the admin's
        # session. The download view serves it as an attachment instead.
        attr = FormEntryAdmin.entry_file_attr_name(key).removeprefix("entry_file_")
        rendered = []
        for index, meta in enumerate(items):
            label = meta.get("filename") or meta.get("name") or "?"
            if meta.get("name"):
                rendered.append(
                    format_html(
                        '<a href="{}" download>{}</a>',
                        reverse(
                            "admin:djangocms_form_builder_formentry_download",
                            args=[obj.pk, attr, index],
                        ),
                        label,
                    )
                )
            else:
                # Entry without a storage name: cannot be served by the
                # download view. Show where it is, but do not link to it.
                rendered.append(format_html("{} ({})", label, meta.get("url", "?")))
        if len(rendered) == 1:
            return rendered[0]
        return format_html(
            "<ul>{}</ul>",
            format_html_join("", "<li>{}</li>", ((item,) for item in rendered)),
        )

    def get_urls(self):
        return [
            path(
                "<path:object_id>/file/<str:key>/<int:index>/",
                self.admin_site.admin_view(self.download_view),
                name="djangocms_form_builder_formentry_download",
            ),
            *super().get_urls(),
        ]

    def download_view(self, request, object_id, key, index):
        """Serve an uploaded file as a download - never inline."""
        obj = self.get_object(request, object_id)
        if obj is None:
            raise Http404
        if not self.has_view_or_change_permission(request, obj):
            raise PermissionDenied
        try:
            items = FormEntry.get_file_entry_items(
                obj.entry_data.get(self.entry_file_key_from_attr(key))
            )
            meta = items[index]
            name = meta["name"]
        except (ValueError, UnicodeDecodeError, IndexError, KeyError):
            raise Http404 from None
        try:
            file = FILE_FIELD_STORAGE.open(name, "rb")
        except (OSError, ValueError):
            raise Http404 from None
        response = FileResponse(
            file,
            as_attachment=True,
            filename=meta.get("filename") or name.rsplit("/", 1)[-1],
            content_type="application/octet-stream",
        )
        response["X-Content-Type-Options"] = "nosniff"
        response["Content-Security-Policy"] = "sandbox; default-src 'none'"
        return response

    def __getattr__(self, name):
        if name.startswith("entry_file_"):
            try:
                key = self.entry_file_key_from_attr(name)
            except (ValueError, UnicodeDecodeError):
                raise AttributeError(
                    f"{type(self).__name__!r} object has no attribute {name!r}"
                ) from None

            def display(admin, obj, _key=key):
                return FormEntryAdmin.format_entry_file_field(obj, _key)

            display.short_description = key
            return display.__get__(self, type(self))
        raise AttributeError(
            f"{type(self).__name__!r} object has no attribute {name!r}"
        )

    def save_model(self, request, obj, form, change):
        """
        Preserve file payload in ``entry_data`` when those keys are not in the
        entangled form (shown only as readonly links).
        """
        preserved = {}
        if change and obj.pk:
            previous = FormEntry.objects.filter(pk=obj.pk).only("entry_data").first()
            if previous:
                for k in previous.get_file_entry_data_keys():
                    preserved[k] = previous.entry_data[k]
        super().save_model(request, obj, form, change)
        if preserved:
            merged = dict(obj.entry_data)
            merged.update(preserved)
            if merged != obj.entry_data:
                obj.entry_data = merged
                obj.save(update_fields=["entry_data"])
