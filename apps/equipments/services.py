import csv
import io
import openpyxl
from apps.halls.models import Hall
from .models import Equipment

def parse_equipment_row(row):
    if not row or not row[0]:
        return None
    name = str(row[0]).strip()
    if not name:
        return None

    eq_type = str(row[1]).strip() if len(row) > 1 and row[1] is not None and str(row[1]).strip() else 'Máy chiếu'
    
    # parse status
    status_raw = str(row[2]).strip().lower() if len(row) > 2 and row[2] is not None else '1'
    status = status_raw in ['1', 'true', 'hoạt động', 'tốt', 'active', 'ok']

    hall_id = None
    if len(row) > 3 and row[3] is not None:
        try:
            val = str(row[3]).strip()
            if val and val.lower() != 'none':
                hall_id = int(float(val))
        except (ValueError, TypeError):
            hall_id = None

    # Validate hall_id exists if provided
    if hall_id and not Hall.objects.filter(id=hall_id).exists():
        hall_id = None

    return Equipment(
        name=name,
        type=eq_type,
        status=status,
        hall_id=hall_id
    )

def import_equipments_from_file(uploaded_file):
    filename = uploaded_file.name.lower()
    equipments_to_create = []

    if filename.endswith('.csv'):
        file_data = uploaded_file.read().decode('utf-8-sig', errors='ignore')
        reader = csv.reader(io.StringIO(file_data))
        first_row = True
        for row in reader:
            if first_row:
                first_row = False
                # If header row contains 'name' or 'tên', skip it
                if row and ('name' in str(row[0]).lower() or 'tên' in str(row[0]).lower()):
                    continue
            eq = parse_equipment_row(row)
            if eq:
                equipments_to_create.append(eq)

    elif filename.endswith(('.xlsx', '.xls')):
        wb = openpyxl.load_workbook(uploaded_file, data_only=True)
        sheet = wb.active
        first_row = True
        for row in sheet.iter_rows(values_only=True):
            if first_row:
                first_row = False
                if row and ('name' in str(row[0]).lower() or 'tên' in str(row[0]).lower()):
                    continue
            eq = parse_equipment_row(row)
            if eq:
                equipments_to_create.append(eq)
    else:
        raise ValueError("Định dạng file không hỗ trợ. Vui lòng tải file .xlsx, .xls hoặc .csv")

    if not equipments_to_create:
        return 0

    # Bulk create with ignore_conflicts=True
    created = Equipment.objects.bulk_create(equipments_to_create, ignore_conflicts=True)
    return len(created)
