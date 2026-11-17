package com.campuslife.common;

import java.time.Clock;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.time.temporal.ChronoUnit;

/** 统一按 UTC 与微秒精度读取当前时间，对齐 MySQL DATETIME(6)。 */
public final class UtcClock {
    private UtcClock() {
    }

    public static LocalDateTime nowMicros(Clock clock) {
        return LocalDateTime.ofInstant(clock.instant(), ZoneOffset.UTC)
                .truncatedTo(ChronoUnit.MICROS);
    }
}
