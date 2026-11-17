package com.campuslife.voucher;

import static org.junit.jupiter.api.Assertions.assertEquals;
import static org.junit.jupiter.api.Assertions.assertSame;
import static org.junit.jupiter.api.Assertions.assertThrows;
import static org.mockito.Mockito.verify;
import static org.mockito.Mockito.verifyNoInteractions;
import static org.mockito.Mockito.when;

import com.campuslife.common.BusinessException;
import com.campuslife.voucher.VoucherModels.Page;
import com.campuslife.voucher.VoucherModels.MyVoucher;
import java.time.Clock;
import java.time.Instant;
import java.time.LocalDateTime;
import java.time.ZoneOffset;
import java.util.List;
import org.junit.jupiter.api.BeforeEach;
import org.junit.jupiter.api.Test;
import org.junit.jupiter.api.extension.ExtendWith;
import org.mockito.Mock;
import org.mockito.junit.jupiter.MockitoExtension;
import org.springframework.dao.DuplicateKeyException;

@ExtendWith(MockitoExtension.class)
class VoucherServiceTest {
    @Mock VoucherMapper mapper;
    @Mock VoucherClaimTransaction transaction;
    private VoucherService service;

    @BeforeEach
    void setUp() {
        service = new VoucherService(mapper, transaction, Clock.systemUTC());
    }

    @Test
    void mapsDuplicateOnlyWhenThisUserHasAClaimAfterTransactionFailure() {
        when(transaction.claim(3, 8)).thenThrow(new DuplicateKeyException("duplicate"));
        when(mapper.countClaim(3, 8)).thenReturn(1);

        BusinessException result = assertThrows(BusinessException.class, () -> service.claim(3, 8));

        assertEquals("ALREADY_CLAIMED", result.getCode());
        assertEquals(409, result.getStatus().value());
    }

    @Test
    void doesNotCallRandomCodeCollisionADuplicateClaim() {
        DuplicateKeyException collision = new DuplicateKeyException("redeem code collision");
        when(transaction.claim(3, 8)).thenThrow(collision);
        when(mapper.countClaim(3, 8)).thenReturn(0);

        assertSame(collision, assertThrows(DuplicateKeyException.class, () -> service.claim(3, 8)));
    }

    @Test
    void scopesBothPageAndCountToAuthenticatedUserAndUsesLongOffset() {
        long userId = 17;
        long offset = ((long) Integer.MAX_VALUE - 1) * 100;
        when(mapper.countMyVouchers(userId)).thenReturn(1L);
        when(mapper.findMyVouchers(userId, offset, 100)).thenReturn(List.of());

        Page<MyVoucher> result = service.listMine(userId, Integer.MAX_VALUE, 100);

        assertEquals(1, result.total());
        assertEquals(Integer.MAX_VALUE, result.page());
        verify(mapper).countMyVouchers(userId);
        verify(mapper).findMyVouchers(userId, offset, 100);
    }

    @Test
    void rejectsUnboundedPagingBeforeQueryingDatabase() {
        assertThrows(BusinessException.class, () -> service.listMine(3, 1, 101));
        assertThrows(BusinessException.class, () -> service.listMine(3, 0, 10));

        verifyNoInteractions(mapper, transaction);
    }

    @Test
    void marksUnredeemedExpiredVouchersAsExpiredInMyList() {
        Instant fixed = Instant.parse("2026-10-03T04:00:00Z");
        LocalDateTime now = LocalDateTime.ofInstant(fixed, ZoneOffset.UTC);
        VoucherService fixedService = new VoucherService(mapper, transaction, Clock.fixed(fixed, ZoneOffset.UTC));
        when(mapper.countMyVouchers(3L)).thenReturn(3L);
        when(mapper.findMyVouchers(3L, 0L, 10)).thenReturn(List.of(
                new MyVoucher("a", 1L, "0".repeat(32), now.plusMinutes(1), "ISSUED", now.minusDays(1), "有效券", "咖啡店", null),
                new MyVoucher("b", 2L, "1".repeat(32), now, "ISSUED", now.minusDays(2), "到期券", "咖啡店", null),
                new MyVoucher("c", 3L, "2".repeat(32), now.minusDays(1), "REDEEMED", now.minusDays(3), "已核销", "咖啡店", now.minusDays(2))
        ));

        Page<MyVoucher> result = fixedService.listMine(3L, 1, 10);

        assertEquals(List.of("ISSUED", "EXPIRED", "REDEEMED"),
                result.items().stream().map(MyVoucher::status).toList());
    }
}
