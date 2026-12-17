from datetime import timedelta
from pathlib import Path
from tempfile import TemporaryDirectory

from django.contrib import admin
from django.contrib.auth import get_user_model
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from .models import Category, Comment, Location, Post

User = get_user_model()


class BlogWorkflowsTests(TestCase):
    """Проверить авторизацию, запись данных и доступность публикаций."""

    @classmethod
    def setUpTestData(cls):
        cls.author = User.objects.create_user(
            username='author', email='author@example.com',
            password='Example-Password-7429!',
        )
        cls.reader = User.objects.create_user(username='reader')
        cls.category = Category.objects.create(
            title='Заметки', description='Описание', slug='notes',
        )
        cls.post = Post.objects.create(
            title='Публикация', text='Полный текст', author=cls.author,
            category=cls.category, pub_date=timezone.now() - timedelta(days=1),
        )

    def test_owner_can_read_hidden_post_but_other_users_cannot(self):
        self.post.is_published = False
        self.post.save()
        url = reverse('blog:post_detail', args=[self.post.pk])
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.reader)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.force_login(self.author)
        self.assertContains(self.client.get(url), self.post.title)

    def test_non_author_cannot_change_or_delete_post(self):
        self.client.force_login(self.reader)
        for route in ('blog:edit_post', 'blog:delete_post'):
            with self.subTest(route=route):
                response = self.client.post(
                    reverse(route, args=[self.post.pk]),
                    {'title': 'Подмена', 'author': self.reader.pk},
                )
                self.assertRedirects(
                    response,
                    reverse('blog:post_detail', args=[self.post.pk]),
                )
        self.post.refresh_from_db()
        self.assertEqual(self.post.title, 'Публикация')
        self.assertEqual(self.post.author, self.author)

    def test_comment_must_belong_to_post_in_url(self):
        self.client.force_login(self.author)
        comment = Comment.objects.create(
            post=self.post, author=self.author, text='Комментарий',
        )
        for route in ('blog:edit_comment', 'blog:delete_comment'):
            with self.subTest(route=route):
                response = self.client.post(
                    reverse(route, args=[self.post.pk + 100, comment.pk]),
                    {'text': 'Подмена'},
                )
                self.assertEqual(response.status_code, 404)
        comment.refresh_from_db()
        self.assertEqual(comment.text, 'Комментарий')

    def test_get_delete_shows_confirmation_without_deleting(self):
        self.client.force_login(self.author)
        response = self.client.get(
            reverse('blog:delete_post', args=[self.post.pk]),
        )
        self.assertContains(response, self.post.text)
        self.assertTemplateUsed(response, 'blog/create.html')
        self.assertTrue(Post.objects.filter(pk=self.post.pk).exists())

    def test_create_ignores_forged_author(self):
        self.client.force_login(self.author)
        response = self.client.post(reverse('blog:create_post'), {
            'title': 'Новая публикация',
            'text': 'Новый текст',
            'pub_date': '2020-01-01T10:00',
            'category': self.category.pk,
            'author': self.reader.pk,
            'is_published': True,
        })
        self.assertRedirects(
            response, reverse('blog:profile', args=[self.author.username]),
        )
        post = Post.objects.get(title='Новая публикация')
        self.assertEqual(post.author, self.author)
        self.assertTrue(post.is_published)

    def test_author_can_create_publish_and_unpublish_draft(self):
        self.client.force_login(self.author)
        response = self.client.get(reverse('blog:create_post'))
        self.assertContains(response, 'name="pub_date"')
        self.assertContains(response, 'name="is_published"')
        data = {
            'title': 'Черновик', 'text': 'Текст черновика',
            'pub_date': '2020-01-01T10:00', 'category': self.category.pk,
        }
        response = self.client.post(reverse('blog:create_post'), data)
        self.assertRedirects(
            response, reverse('blog:profile', args=[self.author.username]),
        )
        post = Post.objects.get(title='Черновик')
        self.assertFalse(post.is_published)
        edit_url = reverse('blog:edit_post', args=[post.pk])
        detail_url = reverse('blog:post_detail', args=[post.pk])
        reader = Client()
        self.assertEqual(reader.get(detail_url).status_code, 404)
        for published in (True, False):
            with self.subTest(published=published):
                if published:
                    data['is_published'] = 'on'
                else:
                    data.pop('is_published')
                self.assertRedirects(
                    self.client.post(edit_url, data), detail_url,
                )
                post.refresh_from_db()
                self.assertEqual(post.is_published, published)
                self.assertEqual(
                    reader.get(detail_url).status_code,
                    200 if published else 404,
                )
                self.assertContains(self.client.get(detail_url), post.title)
                self.assertEqual(
                    self.client.get(edit_url).context['form'][
                        'is_published'
                    ].value(), published,
                )

    def test_deleted_category_preserves_post_and_owner_pages(self):
        self.category.delete()
        self.post.refresh_from_db()
        self.assertIsNone(self.post.category_id)
        detail_url = reverse('blog:post_detail', args=[self.post.pk])
        profile_url = reverse('blog:profile', args=[self.author.username])
        self.assertEqual(self.client.get(detail_url).status_code, 404)
        self.assertNotContains(self.client.get(profile_url), self.post.title)
        self.client.force_login(self.author)
        for url in (profile_url, detail_url):
            with self.subTest(url=url):
                response = self.client.get(url)
                self.assertContains(response, self.post.title)
                self.assertContains(response, 'Без категории')
                self.assertNotContains(response, '/category//')

    def test_all_four_models_are_available_in_admin(self):
        staff = User.objects.create_superuser(
            username='administrator', password='Test-Admin-7429!',
        )
        self.client.force_login(staff)
        for model in (Category, Location, Post, Comment):
            with self.subTest(model=model):
                self.assertTrue(admin.site.is_registered(model))
                self.assertEqual(self.client.get(reverse(
                    f'admin:blog_{model._meta.model_name}_changelist',
                )).status_code, 200)

    def test_profile_edit_changes_current_user_only(self):
        self.client.force_login(self.author)
        response = self.client.post(reverse('blog:edit_profile'), {
            'username': 'renamed', 'first_name': 'Новое', 'last_name': 'Имя',
            'email': 'new@example.com', 'id': self.reader.pk, 'is_staff': True,
        })
        self.assertRedirects(
            response, reverse('blog:profile', args=['renamed']),
        )
        self.author.refresh_from_db()
        self.reader.refresh_from_db()
        self.assertEqual(self.author.username, 'renamed')
        self.assertFalse(self.author.is_staff)
        self.assertEqual(self.reader.username, 'reader')

    def test_username_edit_has_a_working_profile(self):
        user = User.objects.create_user(username='edit')
        self.assertContains(
            self.client.get(reverse('blog:profile', args=[user.username])),
            'Страница пользователя edit',
        )

    def test_feed_uses_two_queries_with_comment_counts(self):
        for number in range(12):
            post = Post.objects.create(
                title=f'Пост {number}', text='Текст', author=self.author,
                category=self.category, pub_date=timezone.now(),
            )
            Comment.objects.create(
                post=post, author=self.reader, text='Комментарий',
            )
        with self.assertNumQueries(2):
            response = self.client.get(reverse('blog:index'))
        self.assertEqual(len(response.context['page_obj']), 10)
        self.assertTrue(all(
            post.comment_count == 1 for post in response.context['page_obj']
        ))

    def test_csrf_failure_uses_custom_template(self):
        client = Client(enforce_csrf_checks=True)
        client.force_login(self.author)
        response = client.post(reverse('blog:create_post'), {})
        self.assertEqual(response.status_code, 403)
        self.assertTemplateUsed(response, 'pages/403csrf.html')

    def test_registration_creates_user_and_allows_login(self):
        response = self.client.post(reverse('registration'), {
            'username': 'new_user',
            'password1': 'Example-New-Password-7429!',
            'password2': 'Example-New-Password-7429!',
        })
        self.assertRedirects(response, reverse('login'))
        self.assertTrue(self.client.login(
            username='new_user', password='Example-New-Password-7429!',
        ))

    def test_password_reset_writes_email_to_file(self):
        with TemporaryDirectory() as directory:
            with override_settings(
                EMAIL_BACKEND=(
                    'django.core.mail.backends.filebased.EmailBackend'
                ),
                EMAIL_FILE_PATH=directory,
            ):
                response = self.client.post(
                    reverse('password_reset'), {'email': self.author.email},
                )
            self.assertRedirects(response, reverse('password_reset_done'))
            messages = list(Path(directory).glob('*.log'))
            self.assertEqual(len(messages), 1)
            self.assertIn(
                '/auth/reset/', messages[0].read_text(encoding='utf-8'),
            )
