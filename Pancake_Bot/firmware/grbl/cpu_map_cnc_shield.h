/*
  cpu_map_cnc_shield.h - grbl-Mega-5X pin map for an Arduino Mega 2560 carrying a CNC Shield V3 (Uno-size).
  Pancake Bot: copy next to cpu_map.h in grbl-Mega-5X's grbl folder (firmware/grbl/README.md, section 1).

  Derived from grbl-Mega-5X's CPU_MAP_2560_RAMPS_BOARD (cpu_map.h).
  Copyright (c) 2012-2016 Sungeun K. Jeon for Gnea Research LLC, 2017-2026 Gauthier Briere.
  Grbl is free software: you can redistribute it and/or modify it under the terms of the
  GNU General Public License as published by the Free Software Foundation, either version 3
  of the License, or (at your option) any later version. See <http://www.gnu.org/licenses/>.

  The shield's pins land on the Mega's D2-D13 and A0-A5, so each axis keeps the shield socket
  it had on the Uno: X slot = X, Y slot = Y (the A slot clones it with jumpers), Z slot = the pump.
  The Mega's A0-A2 have no pin-change interrupt, so the Abort / Hold / Resume buttons go on the
  Mega's A9 / A10 / A11 instead of the shield's A0-A2.
*/

#ifdef CPU_MAP_2560_CNC_SHIELD_V3
  #include "nuts_bolts.h"

  #if N_AXIS != 3
    #error "the CNC Shield V3 pin map has 3 axes: set N_AXIS 3 in config.h"
  #endif
  #if defined(SEPARATE_SPINDLE_LASER_PIN) || defined(USE_OUTPUT_PWM) || defined(USE_ANALOG_INPUT) || defined(USE_DIGITAL_INPUT)
    #error "the CNC Shield V3 pin map has no laser, M67 or input pins: leave those options off in config.h"
  #endif

  // Serial port interrupt vectors
  #define SERIAL_RX USART0_RX_vect
  #define SERIAL_UDRE USART0_UDRE_vect

  // Define ports and pins
  #define DDR(port) DDR##port
  #define _DDR(port) DDR(port)
  #define PORT(port) PORT##port
  #define _PORT(port) PORT(port)
  #define PIN(pin) PIN##pin
  #define _PIN(pin) PIN(pin)

  // Step pulse outputs: the shield's X.STEP, Y.STEP, Z.STEP.
  #define STEP_PORT_0 E
  #define STEP_PORT_1 E
  #define STEP_PORT_2 G
  #define STEP_BIT_0 4  // X Step - Pin D2
  #define STEP_BIT_1 5  // Y Step - Pin D3 (the A slot clones it)
  #define STEP_BIT_2 5  // Z Step (pump) - Pin D4
  #define _STEP_BIT(i) STEP_BIT_##i
  #define STEP_BIT(i) _STEP_BIT(i)
  #define STEP_DDR(i) _DDR(STEP_PORT_##i)
  #define _STEP_PORT(i) _PORT(STEP_PORT_##i)
  #define STEP_PORT(i) _STEP_PORT(i)
  #define STEP_PIN(i) _PIN(STEP_PORT_##i)

  // Direction outputs: the shield's X.DIR, Y.DIR, Z.DIR.
  #define DIRECTION_PORT_0 E
  #define DIRECTION_PORT_1 H
  #define DIRECTION_PORT_2 H
  #define DIRECTION_BIT_0 3 // X Dir - Pin D5
  #define DIRECTION_BIT_1 3 // Y Dir - Pin D6
  #define DIRECTION_BIT_2 4 // Z Dir (pump) - Pin D7
  #define _DIRECTION_BIT(i) DIRECTION_BIT_##i
  #define DIRECTION_BIT(i) _DIRECTION_BIT(i)
  #define DIRECTION_DDR(i) _DDR(DIRECTION_PORT_##i)
  #define _DIRECTION_PORT(i) _PORT(DIRECTION_PORT_##i)
  #define DIRECTION_PORT(i) _DIRECTION_PORT(i)
  #define DIRECTION_PIN(i) _PIN(DIRECTION_PORT_##i)

  // Stepper enable: the shield's one EN pin drives every driver.
  #define STEPPER_DISABLE_PORT_0 H
  #define STEPPER_DISABLE_PORT_1 H
  #define STEPPER_DISABLE_PORT_2 H
  #define STEPPER_DISABLE_BIT_0 5 // Enable - Pin D8
  #define STEPPER_DISABLE_BIT_1 5 // Enable - Pin D8
  #define STEPPER_DISABLE_BIT_2 5 // Enable - Pin D8
  #define STEPPER_DISABLE_BIT(i) STEPPER_DISABLE_BIT_##i
  #define STEPPER_DISABLE_DDR(i) _DDR(STEPPER_DISABLE_PORT_##i)
  #define STEPPER_DISABLE_PORT(i) _PORT(STEPPER_DISABLE_PORT_##i)
  #define STEPPER_DISABLE_PIN(i) _PIN(STEPPER_DISABLE_PORT_##i)

  // Limit switches (read by polling: grbl-Mega-5X has no limit interrupt): the shield's X-/X+, Y-/Y+, Z-/Z+ headers.
  #define MIN_LIMIT_PORT_0 H
  #define MIN_LIMIT_PORT_1 B
  #define MIN_LIMIT_PORT_2 B
  #define MIN_LIMIT_BIT_0 6 // X Limit - Pin D9
  #define MIN_LIMIT_BIT_1 4 // Y Limit - Pin D10
  #define MIN_LIMIT_BIT_2 5 // Z Limit - Pin D11 (nothing fitted)
  #define _MIN_LIMIT_BIT(i) MIN_LIMIT_BIT_##i
  #define MIN_LIMIT_BIT(i) _MIN_LIMIT_BIT(i)
  #define MIN_LIMIT_DDR(i) _DDR(MIN_LIMIT_PORT_##i)
  #define MIN_LIMIT_PORT(i) _PORT(MIN_LIMIT_PORT_##i)
  #define MIN_LIMIT_PIN(i) _PIN(MIN_LIMIT_PORT_##i)

  // Max limits are read too (ORed with min): give them free Mega pins that the pull-ups hold untriggered.
  #define MAX_LIMIT_PORT_0 J
  #define MAX_LIMIT_PORT_1 J
  #define MAX_LIMIT_PORT_2 D
  #define MAX_LIMIT_BIT_0 1 // X Limit Max - Pin D14 (leave empty)
  #define MAX_LIMIT_BIT_1 0 // Y Limit Max - Pin D15 (leave empty)
  #define MAX_LIMIT_BIT_2 2 // Z Limit Max - Pin D19 (leave empty)
  #define _MAX_LIMIT_BIT(i) MAX_LIMIT_BIT_##i
  #define MAX_LIMIT_BIT(i) _MAX_LIMIT_BIT(i)
  #define MAX_LIMIT_DDR(i) _DDR(MAX_LIMIT_PORT_##i)
  #define MAX_LIMIT_PORT(i) _PORT(MAX_LIMIT_PORT_##i)
  #define MAX_LIMIT_PIN(i) _PIN(MAX_LIMIT_PORT_##i)

  // Spindle enable and direction: the shield's SpnEn, SpnDir (unused by the Pancake Bot).
  #define SPINDLE_ENABLE_DDR      DDRB
  #define SPINDLE_ENABLE_PORT     PORTB
  #define SPINDLE_ENABLE_BIT      6 // Pin D12
  #define SPINDLE_DIRECTION_DDR   DDRB
  #define SPINDLE_DIRECTION_PORT  PORTB
  #define SPINDLE_DIRECTION_BIT   7 // Pin D13

  // Coolant: flood (M8) = the shield's CoolEn, which switches the batter valve; mist (M7) = the shield's A4 pin.
  #define COOLANT_FLOOD_DDR   DDRF
  #define COOLANT_FLOOD_PORT  PORTF
  #define COOLANT_FLOOD_BIT   3 // Pin A3
  #define COOLANT_MIST_DDR    DDRF
  #define COOLANT_MIST_PORT   PORTF
  #define COOLANT_MIST_BIT    4 // Pin A4

  // M62 - M65 digital outputs: off-shield Mega pins D16 D17 D23 D25, as on RAMPS.
  #define DIGITAL_OUTPUT_DDR_0  DDRH
  #define DIGITAL_OUTPUT_PORT_0 PORTH
  #define DIGITAL_OUTPUT_BIT_0  1 // Pin D16
  #define DIGITAL_OUTPUT_DDR_1  DDRH
  #define DIGITAL_OUTPUT_PORT_1 PORTH
  #define DIGITAL_OUTPUT_BIT_1  0 // Pin D17
  #define DIGITAL_OUTPUT_DDR_2  DDRA
  #define DIGITAL_OUTPUT_PORT_2 PORTA
  #define DIGITAL_OUTPUT_BIT_2  1 // Pin D23
  #define DIGITAL_OUTPUT_DDR_3  DDRA
  #define DIGITAL_OUTPUT_PORT_3 PORTA
  #define DIGITAL_OUTPUT_BIT_3  3 // Pin D25

  // Buttons (reset, feed hold, cycle start, safety door) need one pin-change port: the Mega's A9-A12, as on RAMPS.
  // NOTE: All CONTROLs pins must be on the same port and not on a port with other input pins (limits).
  #define CONTROL_DDR       DDRK
  #define CONTROL_PIN       PINK
  #define CONTROL_PORT      PORTK
  #define CONTROL_RESET_BIT         1  // Abort - Pin A9
  #define CONTROL_FEED_HOLD_BIT     2  // Hold - Pin A10
  #define CONTROL_CYCLE_START_BIT   3  // Resume - Pin A11
  #define CONTROL_SAFETY_DOOR_BIT   4  // Door - Pin A12 (leave empty)
  #define CONTROL_INT       PCIE2  // Pin change interrupt enable pin
  #define CONTROL_INT_vect  PCINT2_vect
  #define CONTROL_PCMSK     PCMSK2 // Pin change interrupt register
  #define CONTROL_MASK      ((1<<CONTROL_RESET_BIT)|(1<<CONTROL_FEED_HOLD_BIT)|(1<<CONTROL_CYCLE_START_BIT)|(1<<CONTROL_SAFETY_DOOR_BIT))

  // Probe: off-shield, as on RAMPS (unused).
  #define PROBE_DDR       DDRK
  #define PROBE_PIN       PINK
  #define PROBE_PORT      PORTK
  #define PROBE_BIT       7  // Pin A15
  #define PROBE_MASK      (1<<PROBE_BIT)

  // Spindle PWM on Timer5 at D44, off the shield: RAMPS's D6 / D8 / D9 choices are the shield's Y.DIR / EN / X limit.
  // Timer0, Timer1 = stepper.c, Timer3 = sleep.c; Timer5 is unused by grbl-Mega-5X.
  #define SPINDLE_PWM_MAX_VALUE     255.0
  #ifndef SPINDLE_PWM_MIN_VALUE
    #define SPINDLE_PWM_MIN_VALUE   1   // Must be greater than zero.
  #endif
  #define SPINDLE_PWM_OFF_VALUE     0
  #define SPINDLE_PWM_RANGE         (SPINDLE_PWM_MAX_VALUE-SPINDLE_PWM_MIN_VALUE)
  #define SPINDLE_TCCRA_REGISTER    TCCR5A
  #define SPINDLE_TCCRB_REGISTER    TCCR5B
  #define SPINDLE_OCR_REGISTER      OCR5C
  #define SPINDLE_COMB_BIT          COM5C1
  // 1/8 Prescaler, 8-bit Fast PWM mode (TOP = ICR5), like RAMPS's D6 option on Timer4.
  #define SPINDLE_TCCRA_INIT_MASK (1<<WGM51)
  #define SPINDLE_TCCRB_INIT_MASK ((1<<WGM52) | (1<<WGM53) | (1<<CS51))
  #define SPINDLE_OCRA_REGISTER   ICR5
  #define SPINDLE_OCRA_TOP_VALUE  0xFF
  #define SPINDLE_PWM_DDR   DDRL
  #define SPINDLE_PWM_PORT  PORTL
  #define SPINDLE_PWM_BIT   5 // Pin D44

#endif // CPU_MAP_2560_CNC_SHIELD_V3
