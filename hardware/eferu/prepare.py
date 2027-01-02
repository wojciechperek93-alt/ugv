"""Generate a separate build tree from EFeru 4f141cbc97b297e194fd58e56444bd0322f902ac."""
from hashlib import sha256
from pathlib import Path
import shutil
import sys

HERE = Path(__file__).resolve().parent
EXPECTED = {
    "util.c": "e0f38cd366c107977664ea070dec8c6b74cdb5ffe7c3da3a1f853080d3a692c4",
    "bldc.c": "5ce632ca850e8d8ff1a7fd23044329e875ad22759ad580c47d47a12e516581e9",
    "main.c": "0ec7d4caed415d98ce03569c99f386e6d806dff8aad9b0adb245ea0902937f85",
    "BLDC_controller.c": "ebd54ec96cd844a069656bf7eeb7cf5ec63019d0d5a3351400c3fc4988cd55a8",
}
GUARD = """
#include "ugv_sample.h"
#if defined(SIDEBOARD_SERIAL_USART2) || defined(SIDEBOARD_SERIAL_USART3) || defined(DEBUG_SERIAL_USART2) || defined(DEBUG_SERIAL_USART3)
#error UGV requires dedicated serial ports
#endif
#if !defined(VARIANT_USART) || defined(ENABLE_ODOMETRY) || defined(TANK_STEERING) || defined(DUAL_INPUTS)
#error UGV requires VARIANT_USART without odometry, tank or dual inputs
#endif
#if !defined(MOTOR_LEFT_ENA) || !defined(MOTOR_RIGHT_ENA) || !DIAG_ENA || CTRL_TYP_SEL != FOC_CTRL || CTRL_MOD_REQ != VLT_MODE || A2BIT_CONV <= 0
#error UGV requires both motors, diagnostics, FOC voltage mode and valid scale
#endif
#if defined(FEEDBACK_SERIAL_USART2) == defined(FEEDBACK_SERIAL_USART3)
#error Select exactly one feedback port
#endif
#ifdef FEEDBACK_SERIAL_USART2
#if !defined(CONTROL_SERIAL_USART2) || CONTROL_SERIAL_USART2 != 0 || defined(CONTROL_SERIAL_USART3) || defined(DEBUG_SERIAL_USART2) || USART2_BAUD != 115200
#error Invalid UGV USART2
#endif
#define DRIVE_PORT huart2
#else
#if !defined(CONTROL_SERIAL_USART3) || CONTROL_SERIAL_USART3 != 0 || defined(CONTROL_SERIAL_USART2) || defined(DEBUG_SERIAL_USART3) || USART3_BAUD != 115200
#error Invalid UGV USART3
#endif
#define DRIVE_PORT huart3
#endif
static DriveFrame driveTx;
static uint16_t driveSeq;
static uint16_t shutdownReason;
static void driveSend(void) {
    if (DRIVE_PORT.gState != HAL_UART_STATE_READY ||
        __HAL_DMA_GET_COUNTER(DRIVE_PORT.hdmatx) != 0) return;
    uint32_t mask = __get_PRIMASK();
    __disable_irq();
    DriveSample sample = ugvSample;
    __set_PRIMASK(mask);
    sample.flags |= shutdownReason;
    drivePack(&driveTx, sample, A2BIT_CONV, timeoutFlgSerial || timeoutFlgADC || timeoutFlgGen,
              batVoltageCalib, board_temp_deg_c, ++driveSeq);
    HAL_UART_Transmit_DMA(&DRIVE_PORT, (uint8_t *)&driveTx, sizeof(driveTx));
}
// Best effort during existing buzzer delays. Never wait for UART or delay shutdown.
void driveNotice(void) { driveSend(); }
"""
SAMPLE = """
  // Observe the completed FOC step. Do not write to the controller or timers.
  // Voltage mode, BLDC_controller.c:2484. Current cap below requested voltage.
  uint16_t flags = (enableFin ? MOTOR_ENABLE : 0)
      | ((LEFT_TIM->BDTR & TIM_BDTR_MOE) ? PWM_L : 0)
      | ((RIGHT_TIM->BDTR & TIM_BDTR_MOE) ? PWM_R : 0)
      | ((ABS(curL_DC) > curDC_max) ? CHOP_L : 0)
      | ((ABS(curR_DC) > curDC_max) ? CHOP_R : 0);
  if (enableFin && rtDW_Left.SwitchCase_ActiveSubsystem == 0 &&
      rtDW_Left.Switch2_a < rtDW_Left.Abs1) flags |= LIMIT_L;
  if (enableFin && rtDW_Right.SwitchCase_ActiveSubsystem == 0 &&
      rtDW_Right.Switch2_a < rtDW_Right.Abs1) flags |= LIMIT_R;
  driveEdges(&ugvSample,flags,rtY_Left.z_errCode,rtY_Right.z_errCode);
  ugvSample.dcL = curL_DC;
  ugvSample.dcR = curR_DC;
  ugvSample.iqL = rtY_Left.iq;
  ugvSample.iqR = rtY_Right.iq;
  ugvSample.rpmL = rtY_Left.n_mot;
  ugvSample.rpmR = rtY_Right.n_mot;
"""
SEND = """
    if (main_loop_counter % 2 == 0) driveSend();

"""


def prepare(src, dest):
    if src == dest or src in dest.parents or dest.exists():
        raise SystemExit("Choose a new build directory outside the source tree")
    for name, digest in EXPECTED.items():
        if sha256((src / "Src" / name).read_bytes()).hexdigest() != digest:
            raise SystemExit("Unexpected EFeru source " + name)
    shutil.copytree(src, dest, ignore=shutil.ignore_patterns(".git", ".pio"))
    shutil.copy(HERE / "ugv_sample.h", dest / "Inc")
    shutil.copy(HERE.parents[1] / "firmware/drive_wire.h", dest / "Inc")
    p = dest / "Src/bldc.c"
    s = p.read_text().replace('static uint8_t enableFin', '#include "ugv_sample.h"\n'
                              'volatile DriveSample ugvSample;\nstatic uint8_t enableFin')
    p.write_text(s.replace("  /* Indicate task complete */", SAMPLE + "  /* Indicate task complete */"))
    p = dest / "Src/main.c"
    s = p.read_text()
    i = s.index("#if defined(FEEDBACK_SERIAL_USART2)", s.index("// Local variables"))
    j = s.index("#endif", s.index("static SerialFeedback Feedback;", i))
    s = s[:i] + GUARD + s[j + len("#endif"):]
    i = s.index("    #if", s.index("FEEDBACK SERIAL OUT"))
    j = s.index("    // ####### POWEROFF BY POWER-BUTTON", i)
    s = s[:i] + SEND + s[j:]
    for marker, reason in (("if (TEMP_POWEROFF_ENABLE", "OFF_TEMP"),
                           ("else if ( BAT_DEAD_ENABLE", "OFF_BATTERY"),
                           ("if (inactivity_timeout_counter >", "OFF_IDLE")):
        i = s.index("poweroff();", s.index(marker))
        s = s[:i] + "shutdownReason = " + reason + ";\n      " + s[i:]
    # Button handling blocks in upstream. Revoke enable before waiting.
    s = s.replace("    poweroffPressCheck();",
                  "    shutdownReason = OFF_BUTTON;\n    poweroffPressCheck();\n    shutdownReason = 0;")
    p.write_text(s)
    p = dest / "Src/util.c"
    s = p.read_text().replace("void poweroff(void) {",
                               "extern void driveNotice(void);\nvoid poweroff(void) {")
    i = s.index("    HAL_Delay(100);", s.index("void poweroff(void)"))
    s = s[:i] + "    driveNotice();\n" + s[i:]
    i = s.index("      uint16_t cnt_press", s.index("void poweroffPressCheck(void)"))
    s = s[:i] + "      enable = 0;\n      driveNotice();\n" + s[i:]
    p.write_text(s)


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("prepare.py EFeru_4f141cb NEW_DIRECTORY")
    prepare(*(Path(a).resolve() for a in sys.argv[1:]))
