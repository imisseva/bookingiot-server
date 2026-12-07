from celery import shared_task


@shared_task(name='notifications.process_notification_batch')
def process_notification_batch_task(batch_id):
    """
    Celery Worker task xử lý tuần tự lô gửi Email thông báo của Admin
    và cập nhật tiến trình trực tiếp vào Redis theo thời gian thực.
    """
    from .services import run_notification_batch
    return run_notification_batch(batch_id)
