from django.contrib import admin
from django.urls import path, include
from django.conf import settings
from django.conf.urls.static import static
from rest_framework_simplejwt.views import TokenRefreshView
from django.http import JsonResponse
from accounts.views import EmailLoginView

def health_check(request):
    return JsonResponse({
        "service": "StayMate Django Backend",
        "status": "healthy",
    })
urlpatterns = [
    path('admin/', admin.site.urls),

    path('api/accounts/', include('accounts.urls')),

    path(
        'api/accounts/login/',
        EmailLoginView.as_view(),
        name='token_obtain_pair'
    ),

    path(
        'api/accounts/token/refresh/',
        TokenRefreshView.as_view(),
        name='token_refresh'
    ),
    path('api/hotels/', include('hotels.urls')),
    path("api/enquiries/", include("enquiries.urls")),
    path("health/", health_check),
]

if settings.DEBUG:
    urlpatterns += static(
        settings.MEDIA_URL,
        document_root=settings.MEDIA_ROOT
    )