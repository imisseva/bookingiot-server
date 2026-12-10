import re
import secrets
from django.shortcuts import render, redirect, get_object_or_404
from django.http import JsonResponse
from django.urls import reverse
from django.views.decorators.csrf import csrf_exempt
from django.contrib.auth import authenticate, login, logout
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.cache import cache
from django.db import transaction
from django.utils import timezone
from django.utils.http import url_has_allowed_host_and_scheme
from django.conf import settings
from .models import Account, FaceProfile, FaceSubmission
from .forms import LoginForm, RegisterForm
from .decorators import admin_required
from .face_service import (
    extract_profile_embedding,
    match_face_vector,
    generate_deterministic_vector,
    FaceExtractionError,
)
from .pose_service import (
    analyze_face_pose,
    validate_three_angle_faces,
    FacePoseError,
    FRONT_MAX_YAW_DEG,
    SIDE_MIN_YAW_DEG,
    SIDE_MAX_YAW_DEG,
)
from .supabase_storage import upload_employee_face, delete_supabase_file_by_url


QR_SESSION_TTL_SECONDS = 600  # 10 phút


def _qr_cache_key(token):
    return f"face_qr_sess:{token}"


def _discard_submission(user):
    pending = FaceSubmission.objects.filter(user=user).first()
    if pending:
        pending.delete()
        if pending.photo_url:
            transaction.on_commit(lambda: delete_supabase_file_by_url(pending.photo_url))


def _delete_user_face_id(user):
    """
    Xóa toàn bộ hồ sơ nhận diện khuôn mặt (FaceProfile vector 512-d),
    đặt lại trạng thái `face_enrolled=False` trên Account và dọn ảnh cũ trên Supabase Storage.
    """
    old_urls = set()
    if user.avatar_url and 'defaults/default_avatar.png' not in user.avatar_url:
        old_urls.add(user.avatar_url)

    existing_profile = FaceProfile.objects.filter(user=user).first()
    if existing_profile and existing_profile.photo_url:
        old_urls.add(existing_profile.photo_url)

    with transaction.atomic():
        user = Account.objects.select_for_update().get(pk=user.pk)
        _discard_submission(user)
        deleted_count, _ = FaceProfile.objects.filter(user=user).delete()
        was_enrolled = bool(user.face_enrolled or deleted_count)
        user.face_enrolled = False
        user.face_enrolled_at = None
        user.avatar_url = None
        user.save(update_fields=['face_enrolled', 'face_enrolled_at', 'avatar_url'])

    for url in old_urls:
        delete_supabase_file_by_url(url)

    return was_enrolled


def _enroll_user_three_angles(user, f_front=None, f_left=None, f_right=None, use_demo=False):
    """
    Xác thực 3 góc mặt (MediaPipe Yaw 3D), trích xuất vector 512-d (Hugging Face),
    kiểm tra chống trùng khuôn mặt và lưu/cập nhật vào FaceProfile + Account.
    """
    has_all_three = bool(f_front and f_left and f_right)
    images = []
    pose_summary = ''

    if has_all_three:
        pose_info = validate_three_angle_faces(f_front, f_left, f_right)
        pose_summary = (
            f" (Chính diện: {pose_info['front']['yaw']:+.1f}°, "
            f"Trái: {pose_info['left']['yaw']:+.1f}°, "
            f"Phải: {pose_info['right']['yaw']:+.1f}°)"
        )
        images = [f_front, f_left, f_right]
        vector = extract_profile_embedding(images, crop_face=True)
        samples_count = 3
    else:
        raise FacePoseError(
            'Vui lòng chụp/tải lên đủ 3 ảnh khuôn mặt: 1 ảnh Chính diện, 1 ảnh Quay trái và 1 ảnh Quay phải!'
        )

    dup_threshold = getattr(settings, 'FACE_DUPLICATE_THRESHOLD', 0.65)
    dup_check = match_face_vector(
        vector,
        threshold=dup_threshold,
        margin=0.02,
        exclude_user_id=user.id,
    )
    if dup_check['matched'] and dup_check['user']:
        raise FaceExtractionError(
            f"Khuôn mặt trong ảnh bị trùng với thành viên {dup_check['user'].fullname} (độ khớp {dup_check['similarity']})."
        )

    photo_url = upload_employee_face(images[0], user.username, secrets.token_hex(12)) if images else None
    if not photo_url:
        raise FaceExtractionError('Chưa lưu được ảnh khuôn mặt. Vui lòng gửi lại.')
    with transaction.atomic():
        Account.objects.select_for_update().get(pk=user.pk)
        _discard_submission(user)
        existing_profile = FaceProfile.objects.filter(user=user).first()
        old_photo = existing_profile.photo_url if existing_profile else None
        FaceProfile.objects.update_or_create(
            user=user,
            defaults={
                'vector': vector,
                'samples_count': samples_count,
                'model_name': 'ResNet34-512d',
                'photo_url': photo_url,
            },
        )
        user.face_enrolled = True
        user.face_enrolled_at = timezone.now()
        user.save(update_fields=['face_enrolled', 'face_enrolled_at'])
        if old_photo and old_photo != photo_url:
            transaction.on_commit(lambda: delete_supabase_file_by_url(old_photo))

    return pose_summary


def _collect_three_angle_images(request):
    """
    Thu thập đúng 3 ảnh theo 3 góc bắt buộc: Chính diện (`face_front`), Quay trái (`face_left`), Quay phải (`face_right`).
    Hỗ trợ fallback nếu form gửi 3 ảnh qua `face_files`.
    Trả về tuple (front, left, right) hoặc (None, None, None) nếu thiếu ảnh.
    """
    f_front = request.FILES.get('face_front')
    f_left = request.FILES.get('face_left')
    f_right = request.FILES.get('face_right')

    if f_front and f_left and f_right:
        return f_front, f_left, f_right

    legacy_files = request.FILES.getlist('face_files')
    if len(legacy_files) >= 3:
        return legacy_files[0], legacy_files[1], legacy_files[2]

    return f_front, f_left, f_right


def _resolve_invite_participant_from_next(next_url):
    if not next_url:
        return None
    match = re.match(r'^/bookings/invite/([A-Za-z0-9_-]{8,128})/?$', next_url.strip())
    if not match:
        return None
    from apps.bookings.models import MeetingParticipant
    return MeetingParticipant.objects.select_related('user', 'booking', 'booking__hall').filter(
        invite_token=match.group(1)
    ).first()


def login_view(request):
    raw_next = (request.POST.get('next') or request.GET.get('next') or '').strip()
    if raw_next and url_has_allowed_host_and_scheme(
        url=raw_next,
        allowed_hosts={request.get_host()},
        require_https=request.is_secure(),
    ):
        next_url = raw_next
    else:
        next_url = ''

    invite_participant = _resolve_invite_participant_from_next(next_url)
    switch_to = (request.POST.get('switch_to') or request.GET.get('switch_to') or '').strip()
    prefill_username = invite_participant.user.username if invite_participant else switch_to

    if request.user.is_authenticated:
        if invite_participant and request.user.id != invite_participant.user_id:
            pass
        elif switch_to and request.user.username != switch_to:
            pass
        else:
            return redirect(next_url or 'dashboard')

    if request.method == 'POST':
        form = LoginForm(request.POST)
        if form.is_valid():
            username = form.cleaned_data['username']
            password = form.cleaned_data['password']
            user = authenticate(request, username=username, password=password)
            if user is not None:
                if invite_participant and user.id != invite_participant.user_id:
                    messages.error(
                        request,
                        f'Đường dẫn lời mời này dành cho tài khoản @{invite_participant.user.username} ({invite_participant.user.fullname}). Vui lòng đăng nhập đúng tài khoản!'
                    )
                    prefill_username = invite_participant.user.username
                else:
                    login(request, user)
                    if user.role != 'Admin':
                        messages.success(request, f'Xin chào {user.fullname}, đăng nhập thành công!')
                    return redirect(next_url or 'dashboard')
            else:
                messages.error(request, 'Tài khoản hoặc mật khẩu không chính xác.')
                prefill_username = username
    else:
        form = LoginForm()

    return render(request, 'auth/login.html', {
        'form': form,
        'next_url': next_url,
        'switch_to': switch_to,
        'prefill_username': prefill_username,
        'invite_participant': invite_participant,
    })


def register_view(request):
    is_json = (
        request.headers.get('Accept') == 'application/json'
        or request.GET.get('format') == 'json'
        or request.content_type == 'application/json'
    )

    if request.user.is_authenticated:
        if is_json:
            return JsonResponse({'success': True, 'message': 'Đã đăng nhập.'})
        return redirect('dashboard')

    if request.method == 'POST':
        post_data = request.POST
        if is_json and request.content_type == 'application/json' and request.body:
            try:
                import json
                post_data = json.loads(request.body.decode('utf-8'))
            except Exception:
                pass

        form = RegisterForm(post_data)
        if form.is_valid():
            f_front, f_left, f_right = _collect_three_angle_images(request)
            use_demo = post_data.get('use_demo_face') == '1' or is_json
            has_all_three = bool(f_front and f_left and f_right)

            if not has_all_three and not use_demo:
                err_msg = 'Bắt buộc tải lên đủ 3 ảnh khuôn mặt gồm: 1 ảnh Chính diện, 1 ảnh Quay trái và 1 ảnh Quay phải!'
                if is_json:
                    return JsonResponse({'success': False, 'error': err_msg}, status=400)
                messages.error(request, err_msg)
                return render(request, 'auth/register.html', {'form': form})

            try:
                images = []
                if has_all_three:
                    # Bước 1: Kiểm tra 3 góc mặt (Chính diện / Trái / Phải) ngay tại Backend
                    validate_three_angle_faces(f_front, f_left, f_right)
                    images = [f_front, f_left, f_right]
                    # Bước 2: Đạt chuẩn 3 góc -> Gửi lên Hugging Face (crop_face=True để HF tự cắt mặt & embedding)
                    vector = extract_profile_embedding(images, crop_face=True)
                    samples_count = 3
                else:
                    vector = generate_deterministic_vector(form.cleaned_data['username'])
                    samples_count = 3

                # Kiểm tra trùng khuôn mặt trong DB
                dup_threshold = getattr(settings, 'FACE_DUPLICATE_THRESHOLD', 0.65)
                dup_check = match_face_vector(vector, threshold=dup_threshold, margin=0.02)
                if dup_check['matched'] and dup_check['user']:
                    err_msg = f"Khuôn mặt trong ảnh đã được đăng ký cho tài khoản khác ({dup_check['user'].username} - độ khớp {dup_check['similarity']})."
                    if is_json:
                        return JsonResponse({'success': False, 'error': err_msg}, status=400)
                    messages.error(request, err_msg)
                    return render(request, 'auth/register.html', {'form': form})

                # Tải ảnh chân dung khuôn mặt lên Supabase Storage (Bucket: anh_nhan_vien)
                uploaded_avatar_url = None
                if images:
                    try:
                        uploaded_avatar_url = upload_employee_face(images[0], form.cleaned_data['username'], 1)
                    except Exception:
                        pass

                if images and not uploaded_avatar_url:
                    raise FaceExtractionError('Chưa lưu được ảnh khuôn mặt. Vui lòng gửi lại.')
                with transaction.atomic():
                    account = form.save(commit=False)
                    account.role = 'User'
                    account.set_password(form.cleaned_data['password'])
                    if has_all_three:
                        account.face_enrolled = True
                        account.face_enrolled_at = timezone.now()
                    account.save()

                    if has_all_three:
                        FaceProfile.objects.create(
                            user=account,
                            vector=vector,
                            samples_count=samples_count,
                            model_name='ResNet34-512d',
                            photo_url=uploaded_avatar_url
                        )

                if is_json:
                    return JsonResponse({
                        'success': True,
                        'message': 'Đăng ký tài khoản thành công! Vui lòng đăng nhập.',
                        'username': account.username,
                    })

                messages.success(
                    request,
                    f'Đăng ký tài khoản và trích xuất khuôn mặt AI từ {samples_count} ảnh thành công! Vui lòng đăng nhập.'
                )
                return redirect('login')

            except FacePoseError as exc:
                err_msg = f'Ảnh chưa đạt yêu cầu 3 góc mặt: {exc}'
                if is_json:
                    return JsonResponse({'success': False, 'error': err_msg}, status=400)
                messages.error(request, err_msg)
            except FaceExtractionError as exc:
                err_msg = f'Lỗi xác thực ảnh khuôn mặt AI: {exc}'
                if is_json:
                    return JsonResponse({'success': False, 'error': err_msg}, status=400)
                messages.error(request, err_msg)
            except Exception as exc:
                err_msg = f'Đã xảy ra lỗi khi đăng ký: {exc}'
                if is_json:
                    return JsonResponse({'success': False, 'error': err_msg}, status=400)
                messages.error(request, err_msg)
        else:
            first_err = next(iter(form.errors.values()))[0] if form.errors else 'Dữ liệu không hợp lệ.'
            if is_json:
                return JsonResponse({'success': False, 'error': first_err}, status=400)
            for field, errors in form.errors.items():
                for error in errors:
                    messages.error(request, f'{error}')
    else:
        form = RegisterForm()

    return render(request, 'auth/register.html', {'form': form})


@login_required
def face_enroll_view(request):
    """
    Trang quản lý, cập nhật lại hoặc xóa hồ sơ khuôn mặt cho người dùng đang đăng nhập.
    """
    target_user = request.user
    profile = FaceProfile.objects.filter(user=target_user).first()
    form_error = False

    if request.method == 'POST':
        f_front, f_left, f_right = _collect_three_angle_images(request)
        use_demo = request.POST.get('use_demo_face') == '1'

        try:
            pose_summary = _enroll_user_three_angles(
                target_user,
                f_front=f_front,
                f_left=f_left,
                f_right=f_right,
                use_demo=use_demo,
            )
            success_msg = 'Đã đăng ký và kích hoạt Face ID thành công.'
            if request.headers.get('x-requested-with') == 'XMLHttpRequest' or 'application/json' in request.headers.get('accept', ''):
                return JsonResponse({'ok': True, 'message': success_msg})
            messages.success(request, success_msg)
            return redirect('face_enroll')
        except FacePoseError as exc:
            form_error = True
            err_msg = f'Ảnh chưa đạt yêu cầu 3 góc mặt: {exc}'
            if request.headers.get('x-requested-with') == 'XMLHttpRequest' or 'application/json' in request.headers.get('accept', ''):
                return JsonResponse({'ok': False, 'error': err_msg}, status=400)
            messages.error(request, err_msg)
        except FaceExtractionError as exc:
            form_error = True
            err_msg = f'Lỗi xác thực khuôn mặt AI: {exc}'
            if request.headers.get('x-requested-with') == 'XMLHttpRequest' or 'application/json' in request.headers.get('accept', ''):
                return JsonResponse({'ok': False, 'error': err_msg}, status=400)
            messages.error(request, err_msg)

    has_face_id = bool(target_user.face_enrolled or profile)
    if request.headers.get('x-requested-with') == 'XMLHttpRequest' or 'application/json' in request.headers.get('accept', ''):
        return JsonResponse({
            'ok': True,
            'user_id': target_user.id,
            'username': target_user.username,
            'fullname': getattr(target_user, 'fullname', '') or target_user.username,
            'email': target_user.email,
            'role': getattr(target_user, 'role', 'User'),
            'face_enrolled': has_face_id,
            'face_pending': FaceSubmission.objects.filter(user=target_user).exists(),
            'samples_count': profile.samples_count if profile else 0,
            'photo_url': profile.photo_url if profile else (target_user.avatar_url or ''),
        })

    force_open_form = (not has_face_id) or form_error or (request.GET.get('edit') == '1')
    back_url = reverse('admin_dashboard') if getattr(request.user, 'role', '') == 'Admin' else reverse('dashboard')

    return render(request, 'auth/face_enroll.html', {
        'target_user': target_user,
        'is_admin_manage': False,
        'face_pending': FaceSubmission.objects.filter(user=target_user).exists(),
        'face_profile': profile,
        'has_face_id': has_face_id,
        'force_open_form': force_open_form,
        'delete_action_url': reverse('face_delete'),
        'back_url': back_url,
        'hf_url': settings.FACE_EMBEDDING_URL,
    })


@login_required
def face_delete_view(request):
    """Cho phép người dùng tự xóa hồ sơ Face ID của chính mình."""
    if request.method == 'POST':
        was_enrolled = _delete_user_face_id(request.user)
        if request.headers.get('x-requested-with') == 'XMLHttpRequest' or 'application/json' in request.headers.get('accept', ''):
            return JsonResponse({'ok': True, 'message': 'Đã xóa dữ liệu nhận diện khuôn mặt khỏi tài khoản.'})
        if was_enrolled:
            messages.success(
                request,
                'Đã xóa dữ liệu nhận diện khuôn mặt (Face ID) khỏi tài khoản. Bạn có thể đăng ký lại bất cứ lúc nào.'
            )
        else:
            messages.info(request, 'Tài khoản của bạn hiện chưa có dữ liệu Face ID.')
    return redirect('face_enroll')


@login_required
def face_qr_session_create(request):
    """Tạo phiên QR ngắn hạn (10 phút) để điện thoại quét và chụp 3 góc Face ID."""
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Method not allowed'}, status=405)

    target_user = request.user
    raw_target_id = (request.POST.get('target_user_id') or '').strip()
    if raw_target_id and raw_target_id != str(request.user.pk):
        return JsonResponse({"ok": False}, status=403)

    token = secrets.token_urlsafe(24)
    cache.set(
        _qr_cache_key(token),
        {
            'user_id': target_user.id,
            'initiator_id': request.user.id,
            'status': 'pending',
            'message': '',
            'pose_summary': '',
        },
        timeout=QR_SESSION_TTL_SECONDS,
    )
    return JsonResponse({
        'ok': True,
        'token': token,
        'mobile_path': reverse('mobile_face_enroll', args=[token]),
        'status_path': reverse('face_qr_session_status', args=[token]),
        'expires_in': QR_SESSION_TTL_SECONDS,
    })


@login_required
def face_qr_session_status(request, token):
    """Kiểm tra trạng thái phiên quét QR trên máy tính."""
    data = cache.get(_qr_cache_key(token))
    allowed_ids = {data.get('user_id'), data.get('initiator_id')} if data else set()
    if not data or request.user.id not in allowed_ids:
        return JsonResponse({'status': 'expired'})

    return JsonResponse({
        'status': data.get('status', 'pending'),
        'message': data.get('message', ''),
        'pose_summary': data.get('pose_summary', ''),
    })


def _get_valid_qr_session(token):
    data = cache.get(_qr_cache_key(token))
    if not data or data.get('initiator_id') != data.get('user_id'):
        return None, None
    target_user = Account.objects.filter(id=data['user_id']).first()
    if not target_user:
        return None, None
    return data, target_user


@csrf_exempt
def mobile_face_check_pose(request, token):
    """Kiểm tra nhanh từng góc mặt ngay sau khi điện thoại chụp 1 ảnh."""
    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Method not allowed'}, status=405)

    sess, _ = _get_valid_qr_session(token)
    if not sess or sess.get('status') != 'pending':
        return JsonResponse({'ok': False, 'error': 'Phiên QR đã hết hạn, vui lòng quét lại mã QR mới.'}, status=410)

    step = (request.POST.get('step') or '').strip().lower()
    image_file = request.FILES.get('image')
    if not image_file or step not in ('front', 'left', 'right'):
        return JsonResponse({'ok': False, 'error': 'Thiếu ảnh hoặc bước kiểm tra không hợp lệ.'}, status=400)

    label_map = {
        'front': 'Ảnh 1 (Chính diện)',
        'left': 'Ảnh 2 (Quay trái)',
        'right': 'Ảnh 3 (Quay phải)',
    }

    try:
        res = analyze_face_pose(image_file, label=label_map[step])
        yaw = res['yaw']

        if step == 'front' and res['pose'] != 'FRONT':
            return JsonResponse({
                'ok': False,
                'error': f"Chưa nhìn thẳng vào camera (góc hiện tại: {yaw:+.1f}°, cần trong khoảng ±{FRONT_MAX_YAW_DEG:.0f}°).",
            }, status=400)

        if step in ('left', 'right'):
            if abs(yaw) < SIDE_MIN_YAW_DEG:
                return JsonResponse({
                    'ok': False,
                    'error': f"Chưa quay đủ góc (đo được {yaw:+.1f}°, cần nghiêng ít nhất {SIDE_MIN_YAW_DEG:.0f}°).",
                }, status=400)
            if abs(yaw) > SIDE_MAX_YAW_DEG:
                return JsonResponse({
                    'ok': False,
                    'error': f"Quay quá gắt ({yaw:+.1f}°), hãy quay nhẹ khoảng 20°–40°.",
                }, status=400)

        if step == 'right':
            raw_left_yaw = request.POST.get('left_yaw')
            if raw_left_yaw is not None and raw_left_yaw != '':
                try:
                    left_yaw = float(raw_left_yaw)
                    if left_yaw * yaw >= 0:
                        return JsonResponse({
                            'ok': False,
                            'error': f"Ảnh Quay phải ({yaw:+.1f}°) đang quay cùng phía với Ảnh Quay trái ({left_yaw:+.1f}°). Hãy quay sang phía ngược lại!",
                        }, status=400)
                except ValueError:
                    pass

        return JsonResponse({
            'ok': True,
            'yaw': yaw,
            'pose': res['pose'],
            'message': f"{label_map[step]} đạt chuẩn ({yaw:+.1f}°).",
        })
    except FacePoseError as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)


@csrf_exempt
def mobile_face_enroll_view(request, token):
    """Trang camera trên điện thoại sau khi quét QR để chụp 3 góc Face ID."""
    sess, target_user = _get_valid_qr_session(token)

    if request.method == 'GET':
        if not sess or not target_user:
            return render(request, 'auth/face_enroll_mobile.html', {'expired': True, 'token': token})
        if sess.get('status') == 'completed':
            return render(request, 'auth/face_enroll_mobile.html', {
                'completed': True,
                'target_user': target_user,
                'token': token,
            })
        return render(request, 'auth/face_enroll_mobile.html', {
            'expired': False,
            'completed': False,
            'target_user': target_user,
            'token': token,
        })

    if request.method != 'POST':
        return JsonResponse({'ok': False, 'error': 'Method not allowed'}, status=405)

    if not sess or not target_user or sess.get('status') != 'pending':
        return JsonResponse({'ok': False, 'error': 'Phiên QR đã hết hạn hoặc đã hoàn tất.'}, status=410)

    f_front, f_left, f_right = _collect_three_angle_images(request)
    try:
        pose_summary = _enroll_user_three_angles(
            target_user,
            f_front=f_front,
            f_left=f_left,
            f_right=f_right,
            use_demo=False,
        )
        ok_msg = "Đã đăng ký và kích hoạt Face ID thành công."
        cache.set(
            _qr_cache_key(token),
            {
                'user_id': target_user.id,
                'initiator_id': sess.get('initiator_id', target_user.id),
                'status': 'completed',
                'message': ok_msg,
                'pose_summary': pose_summary,
            },
            timeout=180,
        )
        return JsonResponse({
            'ok': True,
            'message': ok_msg,
            'pose_summary': pose_summary,
        })
    except (FacePoseError, FaceExtractionError) as exc:
        return JsonResponse({'ok': False, 'error': str(exc)}, status=400)
    except Exception as exc:
        return JsonResponse({'ok': False, 'error': f'Lỗi xử lý Face ID: {exc}'}, status=500)


def logout_view(request):
    logout(request)
    messages.info(request, 'Bạn đã đăng xuất khỏi hệ thống.')
    return redirect('login')


@admin_required
def admin_accounts_list(request):
    from django.core.paginator import Paginator
    accounts = Account.objects.exclude(id=request.user.id).select_related('face_profile', 'face_submission').order_by('id')

    paginator = Paginator(accounts, 8)
    page_number = request.GET.get('page')
    page_obj = paginator.get_page(page_number)

    return render(request, 'admin/accounts/index.html', {
        'accounts': page_obj,
        'page_obj': page_obj,
    })


@admin_required
def review_face_submission(request, account_id, submission_id):
    if request.method != 'POST' or request.POST.get('decision') not in ('approve', 'reject'):
        return JsonResponse({'ok': False}, status=400)
    with transaction.atomic():
        user = get_object_or_404(Account.objects.select_for_update(), pk=account_id)
        submission = get_object_or_404(FaceSubmission, pk=submission_id, user=user)
        if request.POST['decision'] == 'approve':
            duplicate = match_face_vector(submission.vector, threshold=getattr(settings, 'FACE_DUPLICATE_THRESHOLD', 0.65), margin=0.02, exclude_user_id=user.pk)
            if duplicate['matched']:
                messages.error(request, 'Khuôn mặt đã được sử dụng bởi tài khoản khác.')
                return redirect('admin_accounts_list')
            FaceProfile.objects.update_or_create(user=user, defaults={
                'vector': submission.vector, 'photo_url': submission.photo_url,
                'model_name': submission.model_name, 'samples_count': submission.samples_count,
            })
            user.face_enrolled = True
            user.face_enrolled_at = timezone.now()
            user.save(update_fields=['face_enrolled', 'face_enrolled_at'])
            submission.delete()
        else:
            _discard_submission(user)
    return redirect('admin_accounts_list')


@admin_required
def admin_account_delete(request, account_id):
    account = get_object_or_404(Account, id=account_id)

    if account.id == request.user.id:
        messages.error(request, 'Bạn không thể tự xóa tài khoản của chính mình.')
        return redirect('admin_accounts_list')

    if account.bookings.exists():
        messages.error(request, 'Không thể xóa tài khoản này vì họ đang có các cuộc họp trong hệ thống.')
        return redirect('admin_accounts_list')

    username = account.username
    _delete_user_face_id(account)
    account.delete()
    messages.success(request, f'Đã xóa tài khoản {username} thành công!')
    return redirect('admin_accounts_list')
