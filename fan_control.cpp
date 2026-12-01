#include <driver/gpio.h>
#include <esp_timer.h>

#include "fan_control.h"

namespace
{
    const uint8_t LEDC_CHANNEL = 0;
    const uint32_t PWM_FREQ_HZ = 25000;
    const uint8_t PWM_BITS = 8;
    const uint32_t REPORT_MS = 2000;
    // A fan gives 2 pulses per revolution, so edges closer than 2 ms would mean
    // more than 15000 rpm: that is PWM noise on the tach wire.
    const uint32_t MIN_EDGE_US = 2000;
    const uint8_t TACH_PINS[2] = {FAN_TACH1_PIN, FAN_TACH2_PIN};

    volatile uint32_t pulses[2] = {0, 0};
    volatile uint32_t lastEdgeUs[2] = {0, 0};
    volatile uint8_t duty = 100;
    volatile bool failsafe = true;
    esp_timer_handle_t failsafeTimer = nullptr;
    uint32_t lastReportMs = 0;

    void IRAM_ATTR onTach(void *arg)
    {
        const int i = (int)arg;
        const uint32_t now = micros();
        if (now - lastEdgeUs[i] < MIN_EDGE_US)
            return;
        lastEdgeUs[i] = now;
        pulses[i]++;
    }

    void apply(uint8_t percent)
    {
        duty = percent;
        ledcWrite(LEDC_CHANNEL, (percent * 255 + 50) / 100);
    }

    // Runs in the esp_timer task, so it also fires while loop() is stuck in a
    // WiFi or MQTT reconnect or in an OTA transfer.
    void onFailsafe(void *)
    {
        failsafe = true;
        apply(100);
    }
}

namespace fancontrol
{
    void begin()
    {
        ledcSetup(LEDC_CHANNEL, PWM_FREQ_HZ, PWM_BITS);
        ledcAttachPin(FAN_PWM_PIN, LEDC_CHANNEL);
        apply(100);

        esp_timer_create_args_t args = {};
        args.callback = &onFailsafe;
        args.name = "fan_failsafe";
        esp_timer_create(&args, &failsafeTimer);

        for (int i = 0; i < 2; i++)
        {
            gpio_reset_pin((gpio_num_t)TACH_PINS[i]); // GPIO20/21 boot as UART0
            pinMode(TACH_PINS[i], INPUT_PULLUP);
            attachInterruptArg(TACH_PINS[i], onTach, (void *)i, FALLING);
        }
        lastReportMs = millis();
    }

    void handleCommand(const byte *payload, unsigned int length)
    {
        if (length == 0 || length > 3 || failsafeTimer == nullptr)
            return;
        int value = 0;
        for (unsigned int i = 0; i < length; i++)
        {
            if (payload[i] < '0' || payload[i] > '9')
                return;
            value = value * 10 + (payload[i] - '0');
        }
        if (value > 100)
            return;

        esp_timer_stop(failsafeTimer); // fails harmlessly when not running
        failsafe = false;
        apply(value);
        esp_timer_start_once(failsafeTimer, (uint64_t)FAN_FAILSAFE_MS * 1000);
    }

    bool poll(String &json)
    {
        const uint32_t elapsed = millis() - lastReportMs;
        if (elapsed < REPORT_MS)
            return false;
        lastReportMs += elapsed;

        uint32_t count[2];
        noInterrupts();
        for (int i = 0; i < 2; i++)
        {
            count[i] = pulses[i];
            pulses[i] = 0;
        }
        interrupts();

        char buffer[96];
        snprintf(buffer, sizeof(buffer), "{\"duty\":%u,\"rpm1\":%lu,\"rpm2\":%lu,\"failsafe\":%s}",
                 (unsigned)duty,
                 (unsigned long)(count[0] * 30000UL / elapsed),
                 (unsigned long)(count[1] * 30000UL / elapsed),
                 failsafe ? "true" : "false");
        json = buffer;
        return true;
    }
}
