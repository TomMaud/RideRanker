from django.urls import path
from . import views

urlpatterns = [
    path("about/", views.about, name="about"),
    path("contact/", views.contact, name="contact"),
    path('', views.rideranking, name='index'),
    path('rideranking/', views.rideranking, name='rideranking'),
    path("rideranking/",views.rideranking, name="rideranking"),
    path("rideranking/", views.rideranking, name="index"),
    path(
        "api/database-search/",
        views.database_search,
        name="database_search"
    ),
    path(
    "api/park-rides/<int:park_id>/",
    views.park_rides,
    name="park_rides"
),
path('register/', views.register, name='register'),
path('login/', views.login_view, name='login'),
path('logout/', views.logout_view, name='logout'),
path('account/', views.account, name='account'),
path('account/<str:account_name>/', views.account, name='account'),
]