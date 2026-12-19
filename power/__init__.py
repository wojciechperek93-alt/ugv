"""POWER: zdalne wybudzanie/wyłączanie SBC UGV (Issue #3).

DEMO = mock; REAL nieaktywny bez jawnej konfiguracji i potwierdzonych
parametrów sprzętowych. Wake nie uzbraja, wyłączenie nie jest E-stopem.
"""
from .power_controller import (  # noqa: F401
    BOOTING, FAULT, OFF, READY_DISARMED, SHUTTING_DOWN, STANDBY,
    UNKNOWN, DemoPowerAdapter, InactiveRealAdapter, PhysicalSnapshot,
    PowerController, PowerError, PowerNotConfiguredError,
    RealPowerAdapter, RealPowerConfig, ReplayGuard, create_adapter,
    validate_wake_schedule)
