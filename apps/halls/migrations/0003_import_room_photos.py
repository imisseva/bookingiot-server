from pathlib import Path

from django.core.files import File
from django.db import migrations


def import_photos(apps, schema_editor):
    rooms = apps.get_model('halls', 'Hall')
    photos = {'https://images.unsplash.com/photo-1497366216548-37526070297c?auto=format&fit=crop&w=800&q=80': 'diamond.jpg', 'https://images.unsplash.com/photo-1497215728101-856f4ea42174?auto=format&fit=crop&w=800&q=80': 'lotus.jpg', 'https://images.unsplash.com/photo-1504384308090-c894fdcc538d?auto=format&fit=crop&w=800&q=80': 'vip.jpg', 'https://images.unsplash.com/photo-1517502884422-41eaead166d4?auto=format&fit=crop&w=800&q=80': 'ruby.jpg'}
    for room in rooms.objects.filter(image_url__in=photos):
        if room.image:
            continue
        filename = photos[room.image_url]
        with (Path(__file__).resolve().parents[1] / 'seed_images' / filename).open('rb') as photo:
            room.image.save(filename, File(photo), save=False)
        room.image_url = None
        room.save(update_fields=['image', 'image_url'])


class Migration(migrations.Migration):
    dependencies = [('halls', '0002_hall_image_hall_image_url')]
    operations = [migrations.RunPython(import_photos, migrations.RunPython.noop)]
