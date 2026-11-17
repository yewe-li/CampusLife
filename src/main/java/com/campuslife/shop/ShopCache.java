package com.campuslife.shop;

import com.fasterxml.jackson.core.JsonProcessingException;
import com.fasterxml.jackson.databind.DeserializationFeature;
import com.fasterxml.jackson.databind.ObjectMapper;
import io.micrometer.core.instrument.Counter;
import io.micrometer.core.instrument.MeterRegistry;
import java.time.Duration;
import java.util.concurrent.ThreadLocalRandom;
import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.beans.factory.annotation.Value;
import org.springframework.data.redis.core.StringRedisTemplate;
import org.springframework.stereotype.Component;

/**
 * 店铺公开详情缓存（Cache Aside）：
 * 1. 空值短暂缓存（30s）防穿透；2. 随机 TTL（300~330s）防雪崩；3. Redis 故障时自动回源数据库。
 */
@Component
public class ShopCache {
    private static final Logger log = LoggerFactory.getLogger(ShopCache.class);
    private static final String NULL_VALUE = "__NULL__";
    private static final Duration NULL_TTL = Duration.ofSeconds(30);

    private final StringRedisTemplate redis;
    private final ObjectMapper json;
    private final String prefix;
    private final Counter hit;
    private final Counter miss;
    private final Counter fallback;

    public ShopCache(StringRedisTemplate redis, ObjectMapper json, MeterRegistry registry,
                     @Value("${app.redis-prefix:campuslife:}") String prefix) {
        this.redis = redis;
        this.json = json;
        this.prefix = prefix;
        this.hit = registry.counter("campuslife.shop.cache", "result", "hit");
        this.miss = registry.counter("campuslife.shop.cache", "result", "miss");
        this.fallback = registry.counter("campuslife.shop.cache", "result", "fallback");
    }

    public Lookup lookup(long id) {
        final String value;
        try {
            value = redis.opsForValue().get(key(id));
        } catch (RuntimeException ex) {
            recordFallback("read", ex);
            return new Lookup(false, false, null);
        }

        if (value == null) {
            miss.increment();
            return new Lookup(false, true, null);
        }
        if (NULL_VALUE.equals(value)) {
            hit.increment();
            return new Lookup(true, true, null);
        }

        try {
            ShopView view = json.readerFor(ShopView.class)
                    .with(DeserializationFeature.FAIL_ON_MISSING_CREATOR_PROPERTIES,
                            DeserializationFeature.FAIL_ON_NULL_FOR_PRIMITIVES)
                    .readValue(value);
            if (view == null || view.id() != id || view.status() != 1
                    || view.name() == null || view.name().isBlank()) {
                throw new IllegalArgumentException("Invalid shop detail cache entry");
            }
            hit.increment();
            return new Lookup(true, true, view);
        } catch (JsonProcessingException | IllegalArgumentException ex) {
            miss.increment();
            log.warn("Shop detail cache entry is invalid; loading public data from database");
            return new Lookup(false, true, null);
        }
    }

    public void store(long id, ShopView detail) {
        try {
            String value = detail == null ? NULL_VALUE : json.writeValueAsString(detail);
            Duration ttl = detail == null
                    ? NULL_TTL
                    : Duration.ofSeconds(300 + ThreadLocalRandom.current().nextLong(31));
            redis.opsForValue().set(key(id), value, ttl);
        } catch (JsonProcessingException | RuntimeException ex) {
            recordFallback("write", ex);
        }
    }

    public void evict(long id) {
        try {
            redis.delete(key(id));
        } catch (RuntimeException ex) {
            // 数据库已提交，缓存删除失败仅记录降级指标与告警，不能误报为更新失败
            recordFallback("invalidate-after-commit", ex);
        }
    }

    private String key(long id) {
        return prefix + "shop:detail:" + id;
    }

    private void recordFallback(String operation, Exception ex) {
        fallback.increment();
        log.warn("Shop detail cache operation {} failed; database result is unaffected ({})",
                operation, ex.getClass().getSimpleName());
    }

    public record Lookup(boolean hit, boolean writable, ShopView detail) {
    }
}
