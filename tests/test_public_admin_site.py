from unittest.mock import Mock, patch

from django.contrib.auth.admin import UserAdmin
from django.contrib.auth.models import User
from django.db import models
from django.http import Http404
from django.test import RequestFactory
from django.urls import URLResolver, path, re_path
from django.urls.resolvers import RegexPattern
from pytest import raises

from public_admin.admin import PublicModelAdmin
from public_admin.exceptions import UnauthorizedModelError
from public_admin.sites import PublicAdminSite, PublicApp


class Beverage(models.Model):
    class Meta:
        app_label = "my_open_house"


class Music(models.Model):
    class Meta:
        app_label = "my_open_house"


class Author(models.Model):
    class Meta:
        app_label = "library"


class Address(models.Model):
    class Meta:
        app_label = "library"


class Auth(models.Model):
    class Meta:
        app_label = "library"


class Login(models.Model):
    class Meta:
        app_label = "library"


class Logout(models.Model):
    class Meta:
        app_label = "library"


class Password(models.Model):
    class Meta:
        app_label = "library"


class Add(models.Model):
    class Meta:
        app_label = "library"


class Delete(models.Model):
    class Meta:
        app_label = "library"


class PublicUserAdmin(PublicModelAdmin, UserAdmin):
    pass


class CustomUserAdmin(UserAdmin):
    def get_urls(self):
        return [
            path("login_as/", Mock(), name="auth_user_login_as"),
            path("soft_delete/", Mock(), name="auth_user_soft_delete"),
            *super().get_urls(),
        ]


class PublicUserAdminWithCustomUrls(PublicModelAdmin, CustomUserAdmin):
    pass


PUBLIC_APPS = (
    PublicApp("my_open_house", ("beverage", "snack")),
    PublicApp("library", ("book", "journal")),
)


def test_init() -> None:
    public_admin = PublicAdminSite("dashboard", PUBLIC_APPS)
    assert not public_admin.actions
    assert not public_admin._global_actions
    assert public_admin.name == "dashboard"


def test_valid_url() -> None:
    public_admin = PublicAdminSite("dashboard", PUBLIC_APPS)
    valid, invalid = path("my_open_house/", Mock()), path("my_open_house/add/", Mock())
    assert public_admin.valid_url(valid)
    assert not public_admin.valid_url(invalid)


def test_valid_url_matches_whole_path_segments() -> None:
    public_admin = PublicAdminSite("dashboard", PUBLIC_APPS)
    for route in (
        "library/author/",
        "library/address/",
        "authors/",
        "<path:object_id>/",
        "<path:object_id>/change/",
    ):
        assert public_admin.valid_url(path(route, Mock())), route
    for route in (
        "auth/user/",
        "login/",
        "login_as/",
        "logout/",
        "password_change/",
        "password_change/done/",
        "add/",
        "soft_delete/",
        "soft-delete/",
        "<path:object_id>/delete/",
    ):
        assert not public_admin.valid_url(path(route, Mock())), route


def test_valid_url_rejects_user_password_route() -> None:
    public_admin = PublicAdminSite("dashboard", PUBLIC_APPS)
    assert not public_admin.valid_url(path("<id>/password/", Mock()))
    assert not public_admin.valid_url(re_path(r"^(?P<id>[^/]+)/password/\Z", Mock()))


def test_valid_url_rejects_app_index_listing_a_forbidden_app() -> None:
    public_admin = PublicAdminSite("dashboard", PUBLIC_APPS)
    app_list = re_path(r"^(?P<app_label>auth|library)/$", Mock(), name="app_list")
    assert not public_admin.valid_url(app_list)
    app_list = re_path(r"^(?P<app_label>library|auth)/$", Mock(), name="app_list")
    assert not public_admin.valid_url(app_list)
    app_list = re_path(r"^(?P<app_label>author|library)/$", Mock(), name="app_list")
    assert public_admin.valid_url(app_list)


def test_real_user_admin_urls_are_filtered() -> None:
    public_admin = PublicAdminSite("dashboard", PublicApp("auth", ("user",)))
    for admin_cls in (PublicUserAdmin, PublicUserAdminWithCustomUrls):
        patterns = {
            url.pattern.regex.pattern
            for url in admin_cls(User, public_admin).get_urls()
        }
        assert patterns == {
            r"^\Z",
            r"^(?P<object_id>.+)/history/\Z",
            r"^(?P<object_id>.+)/change/\Z",
            r"^(?P<object_id>.+)/\Z",
        }


def test_real_app_index_is_dropped_when_auth_is_registered() -> None:
    public_admin = PublicAdminSite(
        "dashboard", (PublicApp("auth", ("user",)), PublicApp("library", ("author",)))
    )
    public_admin.register(User, PublicUserAdmin)
    public_admin.register(Author, PublicModelAdmin)
    assert any(
        "app_label" in url.pattern.regex.pattern for url in public_admin.get_urls()
    )
    patterns = [url.pattern.regex.pattern for url in public_admin.urls[0]]
    assert not any("app_label" in pattern for pattern in patterns)
    assert not any(pattern.startswith("^auth/") for pattern in patterns)
    assert "^library/author/" in patterns


def test_urls_keep_models_named_after_forbidden_words() -> None:
    models_to_register = (Author, Address, Auth, Login, Logout, Password, Add, Delete)
    model_names = tuple(model.__name__.lower() for model in models_to_register)
    public_admin = PublicAdminSite("dashboard", PublicApp("library", model_names))
    for model in models_to_register:
        public_admin.register(model, PublicModelAdmin)

    routes = {str(url.pattern) for url in public_admin.urls[0]}
    assert "login/" not in routes
    assert "logout/" not in routes
    assert "password_change/" not in routes
    assert "password_change/done/" not in routes

    resolver = URLResolver(RegexPattern(r"^/"), public_admin.urls[0])
    factory = RequestFactory()
    for blocked_site_path in (
        "/login/",
        "/logout/",
        "/password_change/",
        "/password_change/done/",
    ):
        match = resolver.resolve(blocked_site_path)
        assert match.url_name is None
        with raises(Http404):
            match.func(factory.get(blocked_site_path), **match.kwargs)

    for model, name in zip(models_to_register, model_names):
        assert f"library/{name}/" in routes
        model_routes = {str(url.pattern) for url in public_admin._registry[model].urls}
        assert "" in model_routes
        assert "add/" not in model_routes
        assert "<path:object_id>/delete/" not in model_routes
        match = resolver.resolve(f"/library/{name}/")
        assert match.url_name == f"library_{name}_changelist"
        detail_match = resolver.resolve(f"/library/{name}/1/change/")
        assert detail_match.url_name == f"library_{name}_change"
        assert resolver.resolve(f"/library/{name}/add/").url_name is None
        assert resolver.resolve(f"/library/{name}/1/delete/").url_name is None


def test_urls() -> None:
    public_admin = PublicAdminSite("dashboard", PUBLIC_APPS)
    with patch.object(PublicAdminSite, "get_urls") as get_urls:
        get_urls.return_value = range(3)
        with patch.object(PublicAdminSite, "valid_url") as valid_url:
            valid_url.side_effect = (True, False, True)
            assert public_admin.urls == ([0, 2], "admin", "dashboard")


def test_has_permission_get() -> None:
    public_admin = PublicAdminSite("dashboard", PUBLIC_APPS)
    request = RequestFactory().get("/")
    assert public_admin.has_permission(request)


def test_has_permission_post() -> None:
    public_admin = PublicAdminSite("dashboard", PUBLIC_APPS)
    request = RequestFactory().post("/")
    request.resolver_match = Mock(url_name="my_open_house_beverage_changelist")
    assert not public_admin.has_permission(request)


def test_has_permission_without_resolver_match() -> None:
    public_admin = PublicAdminSite("dashboard", PUBLIC_APPS)
    request = RequestFactory().get("/")
    request.resolver_match = None
    assert public_admin.has_permission(request)
    request.method = "POST"
    assert not public_admin.has_permission(request)


def test_authorized_model_can_be_registered() -> None:
    public_admin = PublicAdminSite("dashboard", PUBLIC_APPS)
    public_admin.register(Beverage)


def test_non_authorized_model_cannot_be_registered() -> None:
    public_admin = PublicAdminSite("dashboard", PUBLIC_APPS)
    with raises(UnauthorizedModelError):
        public_admin.register(Music)
