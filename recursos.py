"""Límite de recursos del ayudante: como mucho una fracción (por defecto la mitad) de lo que el
resto del PC deja libre.

- CPU (Windows): el ayudante y todos sus procesos van en un Job Object con tope duro de CPU. Cada
  pocos segundos se mide cuánto usa el resto del PC y se reajusta el tope a share × (CPU libre).
  Si el usuario se pone a jugar o a trabajar, el tope baja en segundos; si deja el PC, sube.
- Prioridad: por debajo de lo normal, para que el PC responda siempre primero al usuario.
- Memoria: antes de pedir otra estrella se comprueba que la memoria del ayudante (más un margen)
  no pase de share × (memoria libre + la suya). Si no cabe, espera en vez de pedir trabajo.

--limite 100 lo desactiva. En otros sistemas sólo se baja la prioridad y se vigila la memoria."""
import logging
import os
import threading
import time

log = logging.getLogger('ayudante')
ENV = 'SAKANET_LIMITE'          # Fracción 0-1 que heredan los procesos hijos.
ENV_JOB = 'SAKANET_LIMITE_JOB'  # '1' si el ayudante quedó dentro de su propio Job Object.
MARGIN = 512 << 20              # Memoria extra que se reserva para la siguiente estrella.
MIN_CAP = 0.02                  # Nunca parar del todo: el latido y los envíos deben seguir.
INTERVAL = 2.0


def share():
    """Fracción configurada (None = sin límite)."""
    try:
        value = float(os.environ.get(ENV, ''))
    except ValueError:
        return None
    return value if 0 < value < 1 else None


def next_cap(cap, busy, ours, fraction):
    """Nuevo tope de CPU (0-1 del total). busy: uso total del PC; ours: el del ayudante."""
    others = min(1.0, max(0.0, busy - ours))
    target = max(MIN_CAP, min(fraction, fraction * (1.0 - others)))
    # Bajar al momento (el usuario necesita la CPU ya) y subir poco a poco (sin oscilar).
    return target if target < cap else cap + 0.5 * (target - cap)


def memory_allows(ours, available, fraction, margin=MARGIN):
    """¿Cabe otra estrella sin pasar de fraction × (memoria libre + la del ayudante)?"""
    return ours + margin <= fraction * (available + ours)


# --------------------------------------------------------------------------- Windows
if os.name == 'nt':
    import ctypes
    from ctypes import wintypes

    _k32 = ctypes.WinDLL('kernel32', use_last_error=True)
    _k32.CreateJobObjectW.restype = wintypes.HANDLE
    _k32.GetCurrentProcess.restype = wintypes.HANDLE
    _k32.OpenProcess.restype = wintypes.HANDLE
    _k32.AssignProcessToJobObject.argtypes = (wintypes.HANDLE, wintypes.HANDLE)
    _k32.SetInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p, wintypes.DWORD)
    _k32.QueryInformationJobObject.argtypes = (wintypes.HANDLE, ctypes.c_int, ctypes.c_void_p,
                                               wintypes.DWORD, ctypes.c_void_p)
    _k32.SetPriorityClass.argtypes = (wintypes.HANDLE, wintypes.DWORD)
    _k32.CloseHandle.argtypes = (wintypes.HANDLE,)

    class _Accounting(ctypes.Structure):
        _fields_ = [('TotalUserTime', ctypes.c_longlong), ('TotalKernelTime', ctypes.c_longlong),
                    ('ThisPeriodTotalUserTime', ctypes.c_longlong), ('ThisPeriodTotalKernelTime', ctypes.c_longlong),
                    ('TotalPageFaultCount', wintypes.DWORD), ('TotalProcesses', wintypes.DWORD),
                    ('ActiveProcesses', wintypes.DWORD), ('TotalTerminatedProcesses', wintypes.DWORD)]

    class _CpuRate(ctypes.Structure):
        _fields_ = [('ControlFlags', wintypes.DWORD), ('CpuRate', wintypes.DWORD)]

    class _PidList(ctypes.Structure):
        _fields_ = [('Assigned', wintypes.DWORD), ('Listed', wintypes.DWORD), ('Ids', ctypes.c_size_t * 512)]

    class _MemCounters(ctypes.Structure):
        _fields_ = [('cb', wintypes.DWORD), ('PageFaultCount', wintypes.DWORD)] + [
            (name, ctypes.c_size_t) for name in (
                'PeakWorkingSetSize', 'WorkingSetSize', 'QuotaPeakPagedPoolUsage', 'QuotaPagedPoolUsage',
                'QuotaPeakNonPagedPoolUsage', 'QuotaNonPagedPoolUsage', 'PagefileUsage', 'PeakPagefileUsage')]

    class _MemStatus(ctypes.Structure):
        _fields_ = [('dwLength', wintypes.DWORD), ('dwMemoryLoad', wintypes.DWORD)] + [
            (name, ctypes.c_ulonglong) for name in (
                'ullTotalPhys', 'ullAvailPhys', 'ullTotalPageFile', 'ullAvailPageFile',
                'ullTotalVirtual', 'ullAvailVirtual', 'ullAvailExtendedVirtual')]

    _ACCOUNTING, _PID_LIST, _CPU_RATE = 1, 3, 15
    _RATE_ENABLE, _RATE_HARD_CAP = 0x1, 0x4
    _BELOW_NORMAL = 0x4000

    def _system_times():
        idle, kernel, user = ctypes.c_ulonglong(), ctypes.c_ulonglong(), ctypes.c_ulonglong()
        if not _k32.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
            raise ctypes.WinError(ctypes.get_last_error())
        return idle.value, kernel.value + user.value  # kernel incluye el tiempo ocioso

    def _job_cpu_time(job):
        info = _Accounting()
        if not _k32.QueryInformationJobObject(job, _ACCOUNTING, ctypes.byref(info), ctypes.sizeof(info), None):
            raise ctypes.WinError(ctypes.get_last_error())
        return info.TotalUserTime + info.TotalKernelTime

    def _set_cap(job, cap):
        rate = _CpuRate(_RATE_ENABLE | _RATE_HARD_CAP, max(1, min(10000, int(cap * 10000))))
        if not _k32.SetInformationJobObject(job, _CPU_RATE, ctypes.byref(rate), ctypes.sizeof(rate)):
            raise ctypes.WinError(ctypes.get_last_error())

    def _process_memory(pid):
        handle = _k32.OpenProcess(0x1000 | 0x0010, False, pid)  # QUERY_LIMITED_INFORMATION | VM_READ
        if not handle:
            return 0
        try:
            counters = _MemCounters()
            counters.cb = ctypes.sizeof(counters)
            ok = _k32.K32GetProcessMemoryInfo(handle, ctypes.byref(counters), counters.cb)
            return counters.WorkingSetSize if ok else 0
        finally:
            _k32.CloseHandle(handle)

    def available_memory():
        status = _MemStatus()
        status.dwLength = ctypes.sizeof(status)
        _k32.GlobalMemoryStatusEx(ctypes.byref(status))
        return status.ullAvailPhys

    def helper_memory():
        """Memoria de todos los procesos del ayudante (o sólo de éste si no hay Job propio)."""
        if os.environ.get(ENV_JOB) == '1':
            pids = _PidList()
            # Handle nulo = el Job más interior de este proceso, que es el del ayudante.
            if _k32.QueryInformationJobObject(None, _PID_LIST, ctypes.byref(pids), ctypes.sizeof(pids), None):
                return sum(_process_memory(pids.Ids[n]) for n in range(pids.Listed))
        return _process_memory(os.getpid())

    def _govern(job, fraction):
        cap = fraction
        idle0, total0 = _system_times()
        job0 = _job_cpu_time(job)
        while True:
            time.sleep(INTERVAL)
            try:
                idle1, total1 = _system_times()
                job1 = _job_cpu_time(job)
                total = total1 - total0
                if total > 0:
                    busy = (total - (idle1 - idle0)) / total
                    ours = (job1 - job0) / total  # total ya suma todos los procesadores
                    new = next_cap(cap, busy, ours, fraction)
                    if abs(new - cap) >= 0.005:
                        _set_cap(job, new)
                        cap = new
                idle0, total0, job0 = idle1, total1, job1
            except OSError as error:
                log.warning('Regulador de CPU: %s', error)
                time.sleep(30)

    def _start(fraction):
        current = _k32.GetCurrentProcess()
        _k32.SetPriorityClass(current, _BELOW_NORMAL)  # Los hijos la heredan.
        job = _k32.CreateJobObjectW(None, None)
        if not job or not _k32.AssignProcessToJobObject(job, current):
            return f'prioridad baja; sin tope de CPU (Windows no permitió el Job: {ctypes.get_last_error()})'
        os.environ[ENV_JOB] = '1'
        try:
            _set_cap(job, fraction)
        except OSError as error:
            return f'prioridad baja; sin tope de CPU ({error})'
        threading.Thread(target=_govern, args=(job, fraction), daemon=True, name='regulador-cpu').start()
        return 'tope de CPU que se ajusta solo, prioridad baja y memoria vigilada'

# --------------------------------------------------------------------------- otros sistemas
else:
    def available_memory():
        try:
            with open('/proc/meminfo') as handle:
                for line in handle:
                    if line.startswith('MemAvailable:'):
                        return int(line.split()[1]) * 1024
        except OSError:
            pass
        return 1 << 62  # Desconocida: no bloquear.

    def helper_memory():
        try:
            import resource
            return resource.getrusage(resource.RUSAGE_SELF).ru_maxrss * 1024
        except Exception:
            return 0

    def _start(fraction):
        try:
            os.nice(10)
        except OSError:
            pass
        return 'prioridad baja y memoria vigilada (tope de CPU sólo en Windows)'


def limit(percent):
    """Activa el límite en este proceso y en los que lance. Devuelve una descripción."""
    if percent is None or percent >= 100:
        os.environ.pop(ENV, None)
        return 'sin límite de recursos'
    fraction = max(1, percent) / 100
    os.environ[ENV] = str(fraction)
    return f'como mucho el {percent:g} % de lo que el PC deja libre: ' + _start(fraction)


def memory_ok():
    """¿Puede este ayudante pedir otra estrella sin pasarse de memoria?"""
    fraction = share()
    if fraction is None:
        return True
    try:
        return memory_allows(helper_memory(), available_memory(), fraction)
    except Exception as error:  # Nunca dejar el ayudante parado por un fallo de medición.
        log.warning('No se pudo medir la memoria: %s', error)
        return True
