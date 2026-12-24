package com.campuslife.shop;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertFalse;
import static org.junit.jupiter.api.Assertions.assertTrue;
import static org.mockito.Mockito.mock;
import static org.mockito.Mockito.when;

import com.campuslife.auth.UserPrincipal;
import com.campuslife.support.IntegrationSupport;
import java.time.Clock;
import java.util.concurrent.CountDownLatch;
import java.util.concurrent.Executors;
import java.util.concurrent.TimeUnit;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.Timeout;
import org.springframework.beans.factory.annotation.Autowired;

/** Characterization of the current cache-aside window, not a requirement to keep stale reads. */
class LateCacheFillIT extends IntegrationSupport {
    @Autowired private ShopService shops;
    @Autowired private ShopMapper mapper;
    @Autowired private ShopCache cache;
    @Autowired private Clock clock;

    @Test
    @Timeout(30)
    void oldReadCanRefillRedisAfterCommittedUpdateEvictsTheKey() throws Exception {
        var owner = new UserPrincipal(101, "东校区商户", "MERCHANT");
        var readFinished = new CountDownLatch(1);
        var allowFill = new CountDownLatch(1);
        // Delay the return of the real MySQL row only for this reader, leaving the Spring bean intact.
        ShopMapper delayed = mock(ShopMapper.class);
        when(delayed.findOnline(1)).thenAnswer(call -> {
            ShopRow row = mapper.findOnline(1);
            readFinished.countDown();
            assertTrue(allowFill.await(10, TimeUnit.SECONDS), "Writer did not finish in time");
            return row;
        });
        ShopService reader = new ShopService(delayed, cache, clock);

        try (var executor = Executors.newSingleThreadExecutor()) {
            var first = executor.submit(() -> reader.detail(1));
            try {
                assertTrue(readFinished.await(10, TimeUnit.SECONDS), "Reader did not reach the database");
                // A second reader fills the key, so we can observe actual eviction on commit.
                assertEquals(1800, shops.detail(1).averagePrice());
                assertTrue(cache.lookup(1).hit());
                shops.update(1, new ShopUpdateRequest(null, 2000, null, 0), owner);
                assertFalse(cache.lookup(1).hit());
            } finally {
                allowFill.countDown();
            }
            assertEquals(1800, first.get(10, TimeUnit.SECONDS).averagePrice());
        }

        assertEquals(2000, shops.detailForMerchant(1, owner).averagePrice());
        assertEquals(1800, cache.lookup(1).detail().averagePrice());
        assertEquals(1800, shops.detail(1).averagePrice());
        cache.evict(1);
        assertEquals(2000, shops.detail(1).averagePrice());
    }
}
