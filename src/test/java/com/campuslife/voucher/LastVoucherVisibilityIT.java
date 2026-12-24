package com.campuslife.voucher;

import static org.junit.jupiter.api.Assertions.assertEquals;

import com.campuslife.support.IntegrationSupport;
import org.junit.jupiter.api.Timeout;
import org.junit.jupiter.params.ParameterizedTest;
import org.junit.jupiter.params.provider.CsvSource;
import org.springframework.beans.factory.annotation.Autowired;
import org.springframework.transaction.PlatformTransactionManager;
import org.springframework.transaction.annotation.Isolation;
import org.springframework.transaction.support.TransactionTemplate;

class LastVoucherVisibilityIT extends IntegrationSupport {
    @Autowired private PlatformTransactionManager transactions;
    @Autowired private VoucherMapper mapper;
    @Autowired private VoucherClaimTransaction claims;

    @ParameterizedTest(name = "{0}, winner={1}, second read={2}")
    @CsvSource({
            "READ_COMMITTED,  1, 1",
            "REPEATABLE_READ, 1, 0",
            "READ_COMMITTED,  2, 0"
    })
    @Timeout(30)
    void losingUpdateAndSecondReadUseDifferentVisibilityRules(
            Isolation isolation, long winner, int expectedCount) {
        jdbc.update("UPDATE voucher_stock SET stock=1, initial_stock=1 WHERE voucher_id=1");

        TransactionTemplate reader = new TransactionTemplate(transactions);
        reader.setIsolationLevel(isolation.value());
        TransactionTemplate writer = new TransactionTemplate(transactions);
        // Only the test suspends B to commit A on another connection. The application uses REQUIRED.
        writer.setPropagationBehavior(TransactionTemplate.PROPAGATION_REQUIRES_NEW);
        writer.setIsolationLevel(Isolation.READ_COMMITTED.value());
        reader.executeWithoutResult(b -> {
            assertEquals(0, mapper.countClaim(1, 1));
            writer.executeWithoutResult(a -> claims.claim(winner, 1));
            // This is the order after A commits, not a measurement of how long B waited.
            assertEquals(0, mapper.decrementStock(1));
            assertEquals(expectedCount, mapper.countClaim(1, 1));
        });

        assertEquals(0, jdbc.queryForObject("SELECT stock FROM voucher_stock WHERE voucher_id=1", Integer.class));
        assertEquals(winner, jdbc.queryForObject("SELECT user_id FROM voucher_orders WHERE voucher_id=1", Long.class));
    }
}
