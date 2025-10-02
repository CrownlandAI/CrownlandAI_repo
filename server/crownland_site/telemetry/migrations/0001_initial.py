from django.db import migrations, models
import django.conf
import django.db.models.deletion
import uuid


class Migration(migrations.Migration):

    initial = True

    dependencies = []

    operations = [
        migrations.CreateModel(
            name='ConversationSession',
            fields=[
                ('id', models.UUIDField(primary_key=True, default=uuid.uuid4, serialize=False, editable=False)),
                ('bot_name', models.CharField(default='thevoice', max_length=64, db_index=True)),
                ('persona', models.CharField(default='', max_length=64, blank=True)),
                ('source', models.CharField(default='voice', max_length=16, blank=True)),
                ('created_at', models.DateTimeField(auto_now_add=True)),
                ('updated_at', models.DateTimeField(auto_now=True)),
                ('client_ip', models.CharField(default='', max_length=64, blank=True)),
                ('user_agent', models.TextField(default='', blank=True)),
                ('user', models.ForeignKey(blank=True, null=True, on_delete=django.db.models.deletion.SET_NULL, related_name='voice_sessions', to=django.conf.settings.AUTH_USER_MODEL)),
            ],
            options={
                'ordering': ['-created_at'],
            },
        ),
        migrations.CreateModel(
            name='Interaction',
            fields=[
                ('id', models.BigAutoField(primary_key=True, serialize=False)),
                ('timestamp', models.DateTimeField(auto_now_add=True, db_index=True)),
                ('role', models.CharField(choices=[('user', 'User'), ('assistant', 'Assistant'), ('system', 'System'), ('diagnostic', 'Diagnostic')], default='user', max_length=16, db_index=True)),
                ('content_type', models.CharField(choices=[('text', 'Text'), ('audio', 'Audio'), ('json', 'JSON'), ('other', 'Other')], default='text', max_length=16, db_index=True)),
                ('content_text', models.TextField(blank=True, null=True)),
                ('bytes_count', models.IntegerField(blank=True, null=True)),
                ('is_fallback', models.BooleanField(default=False)),
                ('persona', models.CharField(default='', max_length=64, blank=True)),
                ('source', models.CharField(default='voice', max_length=16, blank=True)),
                ('latency_ms', models.IntegerField(blank=True, null=True)),
                ('session', models.ForeignKey(on_delete=models.deletion.CASCADE, related_name='interactions', to='telemetry.conversationsession')),
            ],
            options={
                'ordering': ['-timestamp', '-id'],
            },
        ),
        migrations.AddIndex(
            model_name='conversationsession',
            index=models.Index(fields=['bot_name', 'created_at'], name='telemetry_cs_bot_created_idx'),
        ),
        migrations.AddIndex(
            model_name='interaction',
            index=models.Index(fields=['role', 'timestamp'], name='telemetry_inter_role_ts_idx'),
        ),
    ]
