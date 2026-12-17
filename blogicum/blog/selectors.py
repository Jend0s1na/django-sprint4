from django.db.models import Count, Q
from django.utils import timezone

from .models import Post


def publication_condition():
    """Вычислить условия доступности на момент текущего запроса."""
    return Q(
        is_published=True,
        pub_date__lte=timezone.now(),
        category__is_published=True,
    )


def with_post_details(queryset=None):
    """Загрузить связанные объекты и число комментариев без N+1."""
    if queryset is None:
        queryset = Post.objects.all()
    return queryset.select_related(
        'author', 'category', 'location',
    ).annotate(comment_count=Count('comments')).order_by(*Post._meta.ordering)


def published_posts(queryset=None):
    """Вернуть только публичные публикации."""
    return with_post_details(queryset).filter(publication_condition())


def visible_posts(user):
    """Разрешить автору просмотр собственных непубличных публикаций."""
    condition = publication_condition()
    if user.is_authenticated:
        condition |= Q(author=user)
    return with_post_details().filter(condition)
