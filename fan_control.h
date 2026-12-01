// Added by this fork: two 4-pin PC fans (the FW13 external cooling fans) on one
// shared 25 kHz PWM output. Two tach inputs; with a fan splitter only TACH1 is wired.
#ifndef FAN_CONTROL_H
#define FAN_CONTROL_H

#include <Arduino.h>

#include "config.h"

#ifndef FAN_PWM_PIN
#define FAN_PWM_PIN 3 // one 220 ohm resistor from this pin to the (split) PWM wire
#endif
#ifndef FAN_TACH1_PIN
#define FAN_TACH1_PIN 20
#endif
#ifndef FAN_TACH2_PIN
#define FAN_TACH2_PIN 21 // U0TXD prints the ROM boot log: through 1 kohm if wired; unused with a splitter
#endif
#ifndef FAN_FAILSAFE_MS
#define FAN_FAILSAFE_MS 30000 // no command for this long -> 100 %
#endif

namespace fancontrol
{
    // Full speed and tach inputs on. Call early in setup(), before WiFi.
    void begin();
    // Payload is a plain integer "0".."100". Anything else is ignored.
    void handleCommand(const byte *payload, unsigned int length);
    // True when a new state report is due; fills `json` with it.
    bool poll(String &json);
}

#endif
