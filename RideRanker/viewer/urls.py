from django.urls import path
from . import views

urlpatterns = [
    path("", views.tcmengineering, name="tcmengineering"),  # home
    path("about/", views.about, name="about"),
    path("contact/", views.contact, name="contact"),
    path('', views.tcmengineering, name='index'),
    path('tcmengineering/', views.tcmengineering, name='tcmengineering'),
    path('displayproject/<str:project_id>/',views.displayproject, name='displayproject'),
    path("rideranking/",views.rideranking, name="rideranking"),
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