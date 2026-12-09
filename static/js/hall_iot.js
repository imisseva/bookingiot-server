/**
 * SpaceBook IoT - Hall Realtime Control & Dual-Channel Sync (Strict Offline/Online State)
 */

document.addEventListener('DOMContentLoaded', function () {
    var configEl = document.getElementById('hallClientConfig');
    if (!configEl) return;

    var hallId = configEl.getAttribute('data-hall-id') || '1';
    var isNodeOnline = configEl.getAttribute('data-node-online') === '1';
    var controlUrl = configEl.getAttribute('data-control-url') || ('/iot/halls/' + hallId + '/control/');
    var liveStateUrl = configEl.getAttribute('data-live-state-url') || ('/api/iot/halls/' + hallId + '/live-state/');
    var wsBaseConfig = configEl.getAttribute('data-ws-base') || '';

    var isDraggingLight = false;
    var isDraggingFan = false;
    var feedbackTimer = null;

    var occWrap = document.getElementById('liveOccWrap');
    var roomCapacity = occWrap ? (occWrap.getAttribute('data-capacity') || '30') : '30';

    function getCsrfToken() {
        var inp = document.querySelector('input[name="csrfmiddlewaretoken"]');
        if (inp && inp.value) return inp.value;
        var match = document.cookie.split('; ').find(function (r) { return r.startsWith('csrftoken='); });
        return match ? match.split('=')[1] : '';
    }

    function escapeHtml(str) {
        var div = document.createElement('div');
        div.textContent = str == null ? '' : String(str);
        return div.innerHTML;
    }

    function showFeedback(msg, isError) {
        var box = document.getElementById('iotControlFeedback');
        if (!box) return;
        box.className = 'alert ' + (isError ? 'alert-danger' : 'alert-success') + ' py-2 px-3 small mb-3';
        box.textContent = msg;
        box.classList.remove('d-none');
        if (feedbackTimer) clearTimeout(feedbackTimer);
        feedbackTimer = setTimeout(function () {
            box.classList.add('d-none');
        }, 3200);
    }

    // =========================================================================
    // 1. CẬP NHẬT TRẠNG THÁI OFFLINE / ONLINE & ĐỒNG BỘ SỐ LIỆU THỰC
    // =========================================================================
    function setControlsEnabled(enabled) {
        var lightSlider = document.getElementById('lightRangeInput');
        var fanSlider = document.getElementById('fanRangeInput');
        var btnLight = document.getElementById('btnSubmitLight');
        var btnFan = document.getElementById('btnSubmitFan');
        var btnAuto = document.getElementById('btnToggleAutoMode');

        if (lightSlider) lightSlider.disabled = !enabled;
        if (fanSlider) fanSlider.disabled = !enabled;
        if (btnLight) {
            btnLight.disabled = !enabled;
            btnLight.textContent = enabled ? 'Áp dụng độ sáng' : 'Trạm đang Offline';
        }
        if (btnFan) {
            btnFan.disabled = !enabled;
            btnFan.textContent = enabled ? 'Áp dụng tốc độ quạt' : 'Trạm đang Offline';
        }
        if (btnAuto) btnAuto.disabled = !enabled;

        document.querySelectorAll('.js-light-preset, .js-fan-preset').forEach(function (b) {
            b.disabled = !enabled;
            if (!enabled) {
                b.classList.remove('btn-primary');
                b.classList.add('btn-outline-secondary');
            }
        });
    }

    function applyOfflinePlaceholders() {
        setControlsEnabled(false);

        var notice = document.getElementById('nodeOfflineNotice');
        if (notice) notice.classList.remove('d-none');

        var fireBanner = document.getElementById('fireAlertBanner');
        if (fireBanner) fireBanner.classList.add('d-none');

        var tEl = document.getElementById('liveTemp');
        if (tEl) {
            tEl.className = 'fs-6 fw-semibold text-muted';
            tEl.textContent = 'Không nhận được';
        }
        var hEl = document.getElementById('liveHum');
        if (hEl) {
            hEl.className = 'fs-6 fw-semibold text-muted';
            hEl.textContent = 'Không nhận được';
        }
        var oEl = document.getElementById('liveOccupancy');
        if (oEl) {
            oEl.className = 'fs-6 fw-semibold text-muted';
            oEl.textContent = 'Không nhận được';
        }
        var fEl = document.getElementById('liveFireStatus');
        if (fEl) {
            fEl.innerHTML = '<span class="fs-6 fw-semibold text-muted">Không nhận được</span>';
        }

        var autoTxt = document.getElementById('autoModeStateText');
        var autoBtn = document.getElementById('btnToggleAutoMode');
        if (autoTxt) autoTxt.textContent = 'Không nhận được';
        if (autoBtn) autoBtn.className = 'btn btn-outline-secondary btn-sm';

        var lBadge = document.getElementById('lightPowerBadge');
        if (lBadge) {
            lBadge.className = 'status-pill status-pill-secondary';
            lBadge.innerHTML = '<span class="status-pill-dot"></span>Không nhận được';
        }
        var lDisp = document.getElementById('lightSliderDisplay');
        if (lDisp) {
            lDisp.className = 'fw-semibold text-muted small';
            lDisp.innerHTML = '<span id="lightSliderVal">Không nhận được</span>';
        }
        var lMeta = document.getElementById('lightSyncMeta');
        if (lMeta) lMeta.textContent = 'Chưa nhận được phản hồi từ Raspberry Pi';

        var fBadge = document.getElementById('fanPowerBadge');
        if (fBadge) {
            fBadge.className = 'status-pill status-pill-secondary';
            fBadge.innerHTML = '<span class="status-pill-dot"></span>Không nhận được';
        }
        var fDisp = document.getElementById('fanSliderDisplay');
        if (fDisp) {
            fDisp.className = 'fw-semibold text-muted small';
            fDisp.innerHTML = '<span id="fanSliderVal">Không nhận được</span>';
        }
        var fMeta = document.getElementById('fanSyncMeta');
        if (fMeta) fMeta.textContent = 'Chưa nhận được phản hồi từ Raspberry Pi';
    }

    function applyLightUI(level, desired, reported, forceSlider) {
        if (!isNodeOnline || level === null || level === undefined) return;
        var lv = Math.max(0, Math.min(100, parseInt(level, 10)));
        var slider = document.getElementById('lightRangeInput');
        var dispEl = document.getElementById('lightSliderDisplay');
        var badgeEl = document.getElementById('lightPowerBadge');
        var metaEl = document.getElementById('lightSyncMeta');

        if (slider && (forceSlider || !isDraggingLight)) {
            slider.value = String(lv);
        }
        if (dispEl && (forceSlider || !isDraggingLight)) {
            dispEl.className = 'fw-bold text-primary fs-4';
            dispEl.innerHTML = '<span id="lightSliderVal">' + lv + '</span>%';
        }
        if (badgeEl) {
            if (lv > 0) {
                badgeEl.className = 'status-pill status-pill-active';
                badgeEl.innerHTML = '<span class="status-pill-dot"></span>Đang sáng (' + lv + '%)';
            } else {
                badgeEl.className = 'status-pill status-pill-secondary';
                badgeEl.innerHTML = '<span class="status-pill-dot"></span>Đang tắt';
            }
        }
        document.querySelectorAll('.js-light-preset').forEach(function (btn) {
            var pVal = parseInt(btn.getAttribute('data-level'), 10);
            if (pVal === lv) {
                btn.classList.remove('btn-outline-secondary');
                btn.classList.add('btn-primary');
            } else {
                btn.classList.remove('btn-primary');
                btn.classList.add('btn-outline-secondary');
            }
        });
        if (metaEl) {
            var html = 'Mức hiện tại: <strong>' + lv + '%</strong>';
            if (reported !== undefined && reported !== null) {
                html += ' &bull; Mạch báo: <strong>' + parseInt(reported, 10) + '%</strong>';
            }
            metaEl.innerHTML = html;
        }
    }

    function applyFanUI(level, desired, reported, forceSlider) {
        if (!isNodeOnline || level === null || level === undefined) return;
        var lv = Math.max(0, Math.min(100, parseInt(level, 10)));
        var slider = document.getElementById('fanRangeInput');
        var dispEl = document.getElementById('fanSliderDisplay');
        var badgeEl = document.getElementById('fanPowerBadge');
        var metaEl = document.getElementById('fanSyncMeta');

        if (slider && (forceSlider || !isDraggingFan)) {
            slider.value = String(lv);
        }
        if (dispEl && (forceSlider || !isDraggingFan)) {
            dispEl.className = 'fw-bold text-primary fs-4';
            dispEl.innerHTML = '<span id="fanSliderVal">' + lv + '</span>%';
        }
        if (badgeEl) {
            if (lv > 0) {
                badgeEl.className = 'status-pill status-pill-active';
                badgeEl.innerHTML = '<span class="status-pill-dot"></span>Đang chạy (' + lv + '%)';
            } else {
                badgeEl.className = 'status-pill status-pill-secondary';
                badgeEl.innerHTML = '<span class="status-pill-dot"></span>Đang tắt';
            }
        }
        document.querySelectorAll('.js-fan-preset').forEach(function (btn) {
            var pVal = parseInt(btn.getAttribute('data-level'), 10);
            if (pVal === lv) {
                btn.classList.remove('btn-outline-secondary');
                btn.classList.add('btn-primary');
            } else {
                btn.classList.remove('btn-primary');
                btn.classList.add('btn-outline-secondary');
            }
        });
        if (metaEl) {
            var html = 'Mức hiện tại: <strong>' + lv + '%</strong>';
            if (reported !== undefined && reported !== null) {
                html += ' &bull; Mạch báo: <strong>' + parseInt(reported, 10) + '%</strong>';
            }
            metaEl.innerHTML = html;
        }
    }

    function applyAutoModeUI(autoMode) {
        if (!isNodeOnline) return;
        var btn = document.getElementById('btnToggleAutoMode');
        var txt = document.getElementById('autoModeStateText');
        if (!btn || !txt) return;
        txt.textContent = autoMode ? 'BẬT' : 'TẮT';
        btn.className = 'btn ' + (autoMode ? 'btn-primary' : 'btn-outline-secondary') + ' btn-sm';
    }

    function applyNodeStatusUI(onlineFlag) {
        isNodeOnline = Boolean(onlineFlag);
        var headerSt = document.getElementById('headerNodeStatus');
        var badgeSt = document.getElementById('panelNodeBadge');
        var notice = document.getElementById('nodeOfflineNotice');

        if (headerSt) {
            headerSt.textContent = isNodeOnline ? 'Online' : 'Offline';
            headerSt.className = isNodeOnline ? 'text-success fw-semibold' : 'text-muted';
        }
        if (badgeSt) {
            badgeSt.className = 'status-pill ' + (isNodeOnline ? 'status-pill-active' : 'status-pill-danger');
            badgeSt.innerHTML = '<span class="status-pill-dot"></span>Trạm: ' + (isNodeOnline ? 'Online' : 'Offline');
        }
        if (!isNodeOnline) {
            applyOfflinePlaceholders();
        } else {
            if (notice) notice.classList.add('d-none');
            setControlsEnabled(true);
        }
    }

    function updateFireUI(fireDetected) {
        var banner = document.getElementById('fireAlertBanner');
        var statusEl = document.getElementById('liveFireStatus');
        if (!isNodeOnline || fireDetected === null || fireDetected === undefined) {
            if (banner) banner.classList.add('d-none');
            if (statusEl) statusEl.innerHTML = '<span class="fs-6 fw-semibold text-muted">Không nhận được</span>';
            return;
        }
        if (banner) {
            banner.classList.toggle('d-none', !fireDetected);
        }
        if (statusEl) {
            statusEl.innerHTML = fireDetected
                ? '<span class="fs-5 fw-bold text-danger">CẢNH BÁO CHÁY</span>'
                : '<span class="fs-5 fw-bold text-success">An toàn</span>';
        }
    }

    function renderCommandsTable(commands) {
        var tbody = document.getElementById('recentCommandsBody');
        if (!tbody || !commands) return;
        if (!commands.length) {
            tbody.innerHTML = '<tr id="emptyCommandsRow"><td colspan="4" class="text-center text-muted py-3 fst-italic">Chưa có lệnh điều khiển nào.</td></tr>';
            return;
        }
        var html = '';
        commands.forEach(function (c) {
            var stClass = 'bg-primary-subtle text-primary border border-primary-subtle';
            if (c.status === 'APPLIED' || c.status === 'ACKED') {
                stClass = 'bg-success-subtle text-success border border-success-subtle';
            } else if (c.status === 'FAILED') {
                stClass = 'bg-danger-subtle text-danger border border-danger-subtle';
            }
            var valTxt = (c.value !== null && c.value !== undefined) ? (c.value + '%') : '';
            html += '<tr id="cmd-row-' + escapeHtml(c.command_id) + '">' +
                '<td class="ps-3 nowrap"><code>' + escapeHtml(c.device_code) + '</code></td>' +
                '<td><strong>' + escapeHtml(valTxt) + '</strong> <span class="text-muted" style="font-size:0.72rem;">(' + escapeHtml(c.source) + ')</span></td>' +
                '<td class="nowrap text-center"><span class="badge ' + stClass + '">' + escapeHtml(c.status) + '</span></td>' +
                '<td class="pe-3 nowrap text-end text-muted">' + escapeHtml(c.created_at) + '</td>' +
                '</tr>';
        });
        tbody.innerHTML = html;
    }

    function renderOccupancyTable(occList) {
        var tbody = document.getElementById('recentOccupancyBody');
        if (!tbody || !occList) return;
        if (!occList.length) {
            tbody.innerHTML = '<tr><td colspan="3" class="text-center text-muted py-3 fst-italic">Chưa có lượt vào/ra nào từ Raspberry Pi.</td></tr>';
            return;
        }
        var html = '';
        occList.forEach(function (oc) {
            var badge = '<span class="badge bg-secondary-subtle text-secondary border">Ra (-1)</span>';
            if (oc.event_type === 'person_entered') {
                badge = '<span class="badge bg-success-subtle text-success border border-success-subtle">Vào (+1)</span>';
            } else if (oc.is_anomaly) {
                badge = '<span class="badge bg-warning-subtle text-warning-emphasis border border-warning-subtle">Bất thường</span>';
            }
            var pName = oc.person_name ? escapeHtml(oc.person_name) : '<span class="text-muted">Cảm biến IR</span>';
            html += '<tr>' +
                '<td class="ps-3 nowrap">' + badge + '</td>' +
                '<td class="text-truncate" style="max-width:140px;">' + pName + '</td>' +
                '<td class="pe-3 text-end text-muted nowrap">' + escapeHtml(oc.occurred_at) + '</td>' +
                '</tr>';
        });
        tbody.innerHTML = html;
    }

    function applyLiveStateSnapshot(live, forceSliders) {
        if (!live) return;
        if (live.capacity) roomCapacity = String(live.capacity);

        applyNodeStatusUI(live.node_online);

        if (live.recent_commands) {
            renderCommandsTable(live.recent_commands);
        }
        if (live.recent_occupancy) {
            renderOccupancyTable(live.recent_occupancy);
        }

        if (!live.node_online) {
            return;
        }

        applyAutoModeUI(live.auto_mode);
        applyLightUI(live.light_level, live.light_desired, live.light_reported, Boolean(forceSliders));
        applyFanUI(live.fan_level, live.fan_desired, live.fan_reported, Boolean(forceSliders));

        var tEl = document.getElementById('liveTemp');
        if (tEl) {
            if (live.temperature !== null && live.temperature !== undefined) {
                tEl.className = 'fs-4 fw-bold text-dark';
                tEl.textContent = parseFloat(live.temperature).toFixed(1) + '°C';
            } else {
                tEl.className = 'fs-6 fw-semibold text-muted';
                tEl.textContent = 'Không nhận được';
            }
        }

        var hEl = document.getElementById('liveHum');
        if (hEl) {
            if (live.humidity !== null && live.humidity !== undefined) {
                hEl.className = 'fs-4 fw-bold text-dark';
                hEl.textContent = parseFloat(live.humidity).toFixed(0) + '%';
            } else {
                hEl.className = 'fs-6 fw-semibold text-muted';
                hEl.textContent = 'Không nhận được';
            }
        }

        var oEl = document.getElementById('liveOccupancy');
        if (oEl) {
            if (live.occupancy !== null && live.occupancy !== undefined) {
                oEl.className = 'fs-4 fw-bold text-dark';
                oEl.textContent = String(live.occupancy) + ' / ' + roomCapacity;
            } else {
                oEl.className = 'fs-6 fw-semibold text-muted';
                oEl.textContent = 'Không nhận được';
            }
        }

        updateFireUI(live.fire_detected);
    }

    // =========================================================================
    // 2. GỬI LỆNH ĐIỀU KHIỂN QUA AJAX (CHỈ KHI TRẠM ĐANG ONLINE)
    // =========================================================================
    function sendControlAjax(paramsObj, btnEl) {
        if (!isNodeOnline) {
            showFeedback('Trạm IoT đang Offline — không thể gửi lệnh điều khiển!', true);
            return;
        }
        var fd = new FormData();
        Object.keys(paramsObj).forEach(function (k) {
            fd.append(k, paramsObj[k]);
        });

        var oldText = null;
        if (btnEl) {
            oldText = btnEl.innerHTML;
            btnEl.disabled = true;
        }

        return fetch(controlUrl, {
            method: 'POST',
            headers: {
                'X-CSRFToken': getCsrfToken(),
                'X-Requested-With': 'XMLHttpRequest'
            },
            body: fd,
            credentials: 'same-origin'
        })
            .then(function (r) { return r.json(); })
            .then(function (res) {
                if (res && res.live) {
                    applyLiveStateSnapshot(res.live, true);
                }
                if (!res || !res.ok) {
                    showFeedback((res && res.error) || 'Không thể gửi lệnh điều khiển.', true);
                    return;
                }
                if (res.message) {
                    showFeedback(res.message, false);
                }
            })
            .catch(function () {
                showFeedback('Lỗi kết nối máy chủ khi gửi lệnh điều khiển.', true);
            })
            .finally(function () {
                if (btnEl && isNodeOnline) {
                    btnEl.disabled = false;
                    if (oldText !== null && btnEl.id !== 'btnToggleAutoMode') {
                        btnEl.innerHTML = oldText;
                    }
                }
            });
    }

    var lightSlider = document.getElementById('lightRangeInput');
    var lightForm = document.getElementById('lightControlForm');
    if (lightSlider) {
        lightSlider.addEventListener('pointerdown', function () { isDraggingLight = true; });
        lightSlider.addEventListener('pointerup', function () { isDraggingLight = false; });
        lightSlider.addEventListener('touchstart', function () { isDraggingLight = true; }, { passive: true });
        lightSlider.addEventListener('touchend', function () { isDraggingLight = false; });
        lightSlider.addEventListener('input', function () {
            if (!isNodeOnline) return;
            var dispEl = document.getElementById('lightSliderDisplay');
            if (dispEl) {
                dispEl.className = 'fw-bold text-primary fs-4';
                dispEl.innerHTML = '<span id="lightSliderVal">' + lightSlider.value + '</span>%';
            }
        });
    }
    if (lightForm) {
        lightForm.addEventListener('submit', function (e) {
            e.preventDefault();
            var lv = lightSlider ? lightSlider.value : 0;
            applyLightUI(lv, lv, null, true);
            sendControlAjax({ cmd_type: 'set_light_level', level: lv }, document.getElementById('btnSubmitLight'));
        });
    }
    document.querySelectorAll('.js-light-preset').forEach(function (btn) {
        btn.addEventListener('click', function () {
            var lv = btn.getAttribute('data-level');
            isDraggingLight = false;
            applyLightUI(lv, lv, null, true);
            sendControlAjax({ cmd_type: 'set_light_level', level: lv }, btn);
        });
    });

    var fanSlider = document.getElementById('fanRangeInput');
    var fanForm = document.getElementById('fanControlForm');
    if (fanSlider) {
        fanSlider.addEventListener('pointerdown', function () { isDraggingFan = true; });
        fanSlider.addEventListener('pointerup', function () { isDraggingFan = false; });
        fanSlider.addEventListener('touchstart', function () { isDraggingFan = true; }, { passive: true });
        fanSlider.addEventListener('touchend', function () { isDraggingFan = false; });
        fanSlider.addEventListener('input', function () {
            if (!isNodeOnline) return;
            var dispEl = document.getElementById('fanSliderDisplay');
            if (dispEl) {
                dispEl.className = 'fw-bold text-primary fs-4';
                dispEl.innerHTML = '<span id="fanSliderVal">' + fanSlider.value + '</span>%';
            }
        });
    }
    if (fanForm) {
        fanForm.addEventListener('submit', function (e) {
            e.preventDefault();
            var lv = fanSlider ? fanSlider.value : 0;
            applyFanUI(lv, lv, null, true);
            sendControlAjax({ cmd_type: 'set_fan_level', level: lv }, document.getElementById('btnSubmitFan'));
        });
    }
    document.querySelectorAll('.js-fan-preset').forEach(function (btn) {
        btn.addEventListener('click', function () {
            var lv = btn.getAttribute('data-level');
            isDraggingFan = false;
            applyFanUI(lv, lv, null, true);
            sendControlAjax({ cmd_type: 'set_fan_level', level: lv }, btn);
        });
    });

    var autoForm = document.getElementById('autoModeForm');
    if (autoForm) {
        autoForm.addEventListener('submit', function (e) {
            e.preventDefault();
            sendControlAjax({ cmd_type: 'toggle_auto_mode' }, document.getElementById('btnToggleAutoMode'));
        });
    }

    // =========================================================================
    // 3. BIỂU ĐỒ & ĐỒNG BỘ KÉP (WEBSOCKET + POLLING 2 GIÂY)
    // =========================================================================
    var chartLabelsEl = document.getElementById('chartLabelsData');
    var chartTempsEl = document.getElementById('chartTempsData');
    var chartHumsEl = document.getElementById('chartHumsData');
    var chartLabels = chartLabelsEl ? JSON.parse(chartLabelsEl.textContent || '[]') : [];
    var chartTemps = chartTempsEl ? JSON.parse(chartTempsEl.textContent || '[]') : [];
    var chartHums = chartHumsEl ? JSON.parse(chartHumsEl.textContent || '[]') : [];

    var sensorChart = null;
    var chartCanvas = document.getElementById('sensorChart');
    if (chartCanvas && window.Chart) {
        sensorChart = new window.Chart(chartCanvas.getContext('2d'), {
            type: 'line',
            data: {
                labels: chartLabels,
                datasets: [
                    {
                        label: 'Nhiệt độ (°C)',
                        data: chartTemps,
                        borderColor: '#ef4444',
                        backgroundColor: 'rgba(239, 68, 68, 0.08)',
                        tension: 0.35,
                        fill: true,
                        pointRadius: 2
                    },
                    {
                        label: 'Độ ẩm (%)',
                        data: chartHums,
                        borderColor: '#0ea5e9',
                        backgroundColor: 'rgba(14, 165, 233, 0.06)',
                        tension: 0.35,
                        fill: true,
                        pointRadius: 2
                    }
                ]
            },
            options: {
                responsive: true,
                plugins: {
                    legend: { position: 'top', labels: { boxWidth: 12, font: { size: 12 } } }
                },
                scales: {
                    y: { beginAtZero: false, grid: { color: '#f1f5f9' } },
                    x: { grid: { display: false } }
                }
            }
        });
    }

    function fetchLiveState() {
        fetch(liveStateUrl, {
            headers: { 'X-Requested-With': 'XMLHttpRequest' },
            credentials: 'same-origin'
        })
            .then(function (r) { return r.json(); })
            .then(function (res) {
                if (res && res.ok && res.live) {
                    applyLiveStateSnapshot(res.live, false);
                }
            })
            .catch(function () {});
    }

    setInterval(fetchLiveState, 2000);

    var wsProtocol = window.location.protocol === 'https:' ? 'wss://' : 'ws://';
    var wsBase = wsBaseConfig || (wsProtocol + window.location.host);
    var wsUrl = wsBase + '/ws/iot/hall/' + hallId + '/';
    var hallSocket = null;
    var wsPingTimer = null;
    var wsReconnectTimer = null;

    function connectHallWebSocket() {
        try {
            hallSocket = new WebSocket(wsUrl);

            hallSocket.onopen = function () {
                if (wsPingTimer) clearInterval(wsPingTimer);
                wsPingTimer = setInterval(function () {
                    if (hallSocket && hallSocket.readyState === WebSocket.OPEN) {
                        try { hallSocket.send(JSON.stringify({ type: 'PING' })); } catch (e) {}
                    }
                }, 25000);
            };

            hallSocket.onmessage = function (e) {
                try {
                    var data = JSON.parse(e.data);
                    if (data.type === 'NODE_STATUS_CHANGED' || data.type === 'NODE_STATUS') {
                        applyNodeStatusUI(data.is_online);
                        if (data.is_online) fetchLiveState();
                    } else if (data.type === 'TELEMETRY_UPDATE') {
                        applyNodeStatusUI(true);
                        fetchLiveState();
                        if (sensorChart && data.temperature !== undefined && data.humidity !== undefined) {
                            sensorChart.data.labels.push(data.timestamp);
                            sensorChart.data.datasets[0].data.push(data.temperature);
                            sensorChart.data.datasets[1].data.push(data.humidity);
                            if (sensorChart.data.labels.length > 20) {
                                sensorChart.data.labels.shift();
                                sensorChart.data.datasets[0].data.shift();
                                sensorChart.data.datasets[1].data.shift();
                            }
                            sensorChart.update();
                        }
                    } else if (data.type === 'DEVICE_STATE_CHANGED') {
                        if (isNodeOnline && data.state && data.state.level !== undefined) {
                            var repLv = (data.reported_state && data.reported_state.level !== undefined) ? data.reported_state.level : null;
                            var desLv = (data.desired_state && data.desired_state.level !== undefined) ? data.desired_state.level : null;
                            if (data.device_code === 'light') {
                                applyLightUI(data.state.level, desLv, repLv, true);
                            } else if (data.device_code === 'fan') {
                                applyFanUI(data.state.level, desLv, repLv, true);
                            }
                        }
                        fetchLiveState();
                    } else if (
                        data.type === 'COMMAND_STATUS_CHANGED' ||
                        data.type === 'OCCUPANCY_UPDATED' ||
                        data.type === 'ATTENDANCE_CHECKIN' ||
                        data.type === 'FIRE_ALERT'
                    ) {
                        fetchLiveState();
                    }
                } catch (err) {}
            };

            hallSocket.onclose = function () {
                if (wsPingTimer) {
                    clearInterval(wsPingTimer);
                    wsPingTimer = null;
                }
                clearTimeout(wsReconnectTimer);
                wsReconnectTimer = setTimeout(connectHallWebSocket, 3000);
            };
        } catch (err) {}
    }

    if (isNodeOnline) {
        if (lightSlider) applyLightUI(lightSlider.value, lightSlider.value, null, true);
        if (fanSlider) applyFanUI(fanSlider.value, fanSlider.value, null, true);
    } else {
        applyOfflinePlaceholders();
    }

    connectHallWebSocket();
});
