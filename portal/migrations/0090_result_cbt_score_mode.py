from django.db import migrations, models
from django.db.models import F


def preserve_existing_exam_totals(apps, schema_editor):
    SubjectResult = apps.get_model('portal', 'SubjectResult')
    SubjectResult.objects.update(manual_exam_score=F('exam_total'))


class Migration(migrations.Migration):

    dependencies = [
        ('portal', '0089_message_action_url_studentbirthdaycelebration'),
    ]

    operations = [
        migrations.AddField(
            model_name='classresultstatus',
            name='use_cbt_scores',
            field=models.BooleanField(default=False),
        ),
        migrations.AddField(
            model_name='subjectresult',
            name='manual_exam_score',
            field=models.DecimalField(decimal_places=2, default=0, max_digits=5),
        ),
        migrations.RunPython(preserve_existing_exam_totals, migrations.RunPython.noop),
    ]
