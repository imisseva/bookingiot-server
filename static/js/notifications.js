/**
 * SpaceBook IoT - Global Notifications & Realtime WebSocket Client
 */

function getCsrfToken() {
    var cookieValue = document.cookie.split('; ').find(function (row) {
        return row.startsWith('csrftoken=');
    });
    return cookieValue ? cookieValue.split('=')[1] : '';
}

function handleStrangerDecision(url, toastId) {
    fetch(url, {
        method: 'POST',
        headers: {
            'X-CSRFToken': getCsrfToken(),
            'X-Requested-With': 'XMLHttpRequest'
        }
    })
        .then(function (r) { return r.json(); })
        .then(function (res) {
            var el = document.getElementById(toastId);
            if (el) {
                var actionBox = el.querySelector('.stranger-actions');
                if (actionBox) {
                    actionBox.innerHTML = '<div class="status-pill status-pill-active w-100 justify-content-center py-2">' +
                        '<i class="bi bi-check-circle me-1"></i>' + (res.message || 'Đã xử lý quyết định') +
                        '</div>';
                }
            }
        })
        .catch(function (err) {
            console.error('Error handling stranger decision:', err);
        });
}

function initGlobalNotifications(options) {
    options = options || {};
    var wsBaseConfig = options.wsBase || '';
    var wsProtocol = window.location.protocol === 'https:' ? 'wss://' : 'ws://';
    var wsBase = wsBaseConfig || (wsProtocol + window.location.host);
    var wsUrl = wsBase + '/ws/notifications/';
    var socket = null;
    var reconnectTimeout = null;
    var pingInterval = null;

    function showNotificationToast(title, bodyHtml, type, autoHide) {
        if (type === undefined) type = 'info';
        if (autoHide === undefined) autoHide = true;

        var container = document.getElementById('toastContainer');
        if (!container) return null;

        var toastId = 'toast-' + Date.now() + '-' + Math.floor(Math.random() * 1000);
        var borderAccent = type === 'danger' ? '#ef4444' : (type === 'success' ? '#10b981' : (type === 'warning' ? '#f59e0b' : '#3b82f6'));
        var icon = type === 'danger' ? 'bi-shield-exclamation text-danger' : (type === 'success' ? 'bi-check-circle-fill text-success' : 'bi-bell-fill text-primary');

        var toastHtml = '' +
            '<div id="' + toastId + '" class="toast toast-custom mb-3 w-100" style="border-left: 4px solid ' + borderAccent + ';" role="alert" aria-live="assertive" aria-atomic="true" data-bs-autohide="' + autoHide + '" data-bs-delay="12000">' +
            '    <div class="toast-header bg-white border-0 pb-0 pt-3 px-3">' +
            '        <i class="bi ' + icon + ' me-2 fs-6"></i>' +
            '        <strong class="me-auto text-dark" style="font-size: 0.9rem;">' + title + '</strong>' +
            '        <small class="text-muted" style="font-size: 0.75rem;">Vừa xong</small>' +
            '        <button type="button" class="btn-close" data-bs-dismiss="toast" aria-label="Close"></button>' +
            '    </div>' +
            '    <div class="toast-body pt-2 pb-3 px-3 text-secondary" style="font-size: 0.86rem;">' +
            bodyHtml +
            '    </div>' +
            '</div>';

        container.insertAdjacentHTML('beforeend', toastHtml);
        var toastEl = document.getElementById(toastId);
        if (window.bootstrap && window.bootstrap.Toast) {
            var toastObj = new window.bootstrap.Toast(toastEl);
            toastObj.show();
        }
        return toastId;
    }

    function connectWebSocket() {
        try {
            socket = new WebSocket(wsUrl);

            socket.onopen = function () {
                if (pingInterval) clearInterval(pingInterval);
                pingInterval = setInterval(function () {
                    if (socket && socket.readyState === WebSocket.OPEN) {
                        try {
                            socket.send(JSON.stringify({ type: 'PING' }));
                        } catch (e) {}
                    }
                }, 25000);
            };

            socket.onmessage = function (e) {
                try {
                    var data = JSON.parse(e.data);

                    if (data.type === 'NEW_BOOKING') {
                        showNotificationToast(
                            'Đăng ký phòng họp mới!',
                            '<strong>' + data.user + '</strong> vừa đăng ký <strong>' + data.hall + '</strong> (' + data.time + ').<br>' +
                            '<a href="/admin/bookings/" class="btn btn-sm btn-primary mt-2"><i class="bi bi-check2-square me-1"></i>Trang Phê duyệt</a>',
                            data.conflict ? 'danger' : 'info'
                        );
                    } else if (data.type === 'STATUS_UPDATED') {
                        var statusType = data.status === 'Duyệt' ? 'success' : (data.status === 'Từ Chối' ? 'danger' : 'warning');
                        var actionBtn = '';
                        if (data.status === 'Duyệt' && data.action_url) {
                            actionBtn = '<div class="mt-2"><a href="' + data.action_url + '" class="btn btn-sm btn-success w-100"><i class="bi bi-people-fill me-1"></i>Thêm thành viên & Quản lý họp</a></div>';
                        }
                        showNotificationToast(
                            'Kết quả duyệt phòng họp!',
                            'Cuộc họp <strong>' + data.title + '</strong> (' + data.hall + ') trạng thái: <strong>' + data.status + '</strong>.' + actionBtn,
                            statusType
                        );
                    } else if (data.type === 'MEETING_INVITE') {
                        showNotificationToast(
                            'Lời mời tham gia cuộc họp!',
                            'Chủ trì <strong>' + data.host + '</strong> mời bạn tham gia <strong>' + data.title + '</strong> tại <strong>' + data.hall + '</strong> (' + data.time + ').' +
                            '<div class="mt-2"><a href="' + data.invite_url + '" class="btn btn-sm btn-primary w-100"><i class="bi bi-envelope-open-fill me-1"></i>Bấm Accept / Decline ngay</a></div>',
                            'info',
                            false
                        );
                    } else if (data.type === 'INVITE_RESPONSE') {
                        var type = data.invite_status === 'ACCEPTED' ? 'success' : 'danger';
                        showNotificationToast(
                            'Phản hồi lời mời họp!',
                            '<strong>' + data.user_fullname + '</strong> vừa phản hồi: <strong>' + data.status_label + '</strong> cho cuộc họp <strong>' + data.title + '</strong>.',
                            type
                        );
                    } else if (data.type === 'STRANGER_ALERT') {
                        var imgHtml = data.snapshot_url ? '<img src="' + data.snapshot_url + '" class="img-fluid rounded border my-2 d-block mx-auto" style="max-height:160px; object-fit: cover;" alt="Ảnh Camera cửa">' : '';
                        showNotificationToast(
                            'CẢNH BÁO AN NINH CỬA PHÒNG!',
                            '<div>Phát hiện <strong>' + data.person_name + '</strong> tại cửa <strong>' + data.hall_name + '</strong></div>' +
                            '<div class="small text-danger mt-1">' + data.reason + ' (Cửa giữ khóa)</div>' +
                            imgHtml,
                            'danger',
                            false
                        );
                    } else if (data.type === 'FIRE_ALERT' || data.type === 'IOT_ALERT') {
                        showNotificationToast(
                            'CẢNH BÁO CHÁY KHẨN CẤP!',
                            '<div class="fw-bold text-danger">' + data.message + '</div>' +
                            '<div class="small text-muted mt-1">Thời điểm: ' + (data.timestamp || 'Vừa xong') + '</div>',
                            'danger',
                            false
                        );
                    } else if (data.type === 'ATTENDANCE_CHECKIN') {
                        var lateBadge = data.is_late
                            ? '<span class="badge bg-danger ms-1">Đi trễ ' + data.late_minutes + 'p</span>'
                            : '<span class="badge bg-success ms-1">Đúng giờ</span>';
                        showNotificationToast(
                            'Điểm danh khuôn mặt AI',
                            '<strong>' + data.fullname + '</strong> vừa vào <strong>' + data.hall_name + '</strong> lúc ' + data.check_in_at + ' ' + lateBadge + '.<br>' +
                            '<small class="text-muted">Số người hiện tại: ' + data.occupancy + '</small>',
                            data.is_late ? 'danger' : 'success'
                        );
                    } else if (data.type === 'GENERAL_NOTIFICATION') {
                        var bodyText = '<div><strong>' + (data.subject || 'Thông báo') + '</strong></div>' +
                            '<div class="mt-1">' + (data.message || '') + '</div>';
                        showNotificationToast('Thông báo từ Ban Quản Trị', bodyText, 'info');
                    }

                    try {
                        window.dispatchEvent(new CustomEvent('sb:notification-ws', { detail: data }));
                    } catch (evErr) {}
                } catch (err) {
                    console.error('Error handling socket message:', err);
                }
            };

            socket.onclose = function () {
                if (pingInterval) {
                    clearInterval(pingInterval);
                    pingInterval = null;
                }
                clearTimeout(reconnectTimeout);
                reconnectTimeout = setTimeout(connectWebSocket, 3000);
            };
        } catch (err) {
            console.error('WebSocket connection error:', err);
        }
    }

    connectWebSocket();
}
