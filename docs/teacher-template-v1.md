# Teacher Template v1 (IRA)

This file defines the first upload contract for teacher files used in IRA scoring.

## Required columns

- `student_id` (string)
- `enrollment_semester` (format `YYYY-I` or `YYYY-II`)
- `career_code` (string)
- `current_semester` (integer, `1..20`)
- `current_avg_grade` (float, `0..100`)
- `failed_courses_current` (integer, `>= 0`)
- `repeated_semester` (boolean)
- `credits_enrolled` (integer, `>= 0`)
- `credits_passed` (integer, `>= 0`, cannot exceed `credits_enrolled`)
- `attendance_rate_current` (float, `0..100`)
- `absences_last_30_days` (integer, `>= 0`)
- `consecutive_absences_max` (integer, `>= 0`)
- `platform_login_frequency` (integer, `>= 0`)
- `assignment_submission_rate` (float, `0..100`)
- `days_since_last_attendance` (integer, `>= 0`)

## Optional columns

- `semester_avg_grade` (float, `0..100`)
- `failed_courses_accumulated` (integer, `>= 0`)
- `expected_credits` (integer, `>= 0`)
- `attendance_rate_previous` (float, `0..100`)
- `late_arrivals_count` (integer, `>= 0`)
- `academic_performance_trend` (enum)

## Allowed enum values

`academic_performance_trend`:

- canonical: `ascending`, `stable`, `descending`, `critical`
- accepted aliases: `ascendente`, `estable`, `descendente`, `critico`, `critica`

## Accepted boolean values

- true: `si`, `yes`, `true`, `1`, `s`, `y`, `t`
- false: `no`, `false`, `0`, `n`, `f`

## Validation command

```bash
python manage.py validate_teacher_excel --file C:\path\teachers_2026_I.xlsx
```

## Import command (validate + persist + score)

```bash
python manage.py import_teacher_excel --file C:\path\teachers_2026_I.xlsx
```
