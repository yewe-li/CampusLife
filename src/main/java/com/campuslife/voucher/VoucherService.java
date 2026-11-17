package com.campuslife.voucher;

import com.campuslife.auth.UserPrincipal;
import com.campuslife.common.BusinessException;
import com.campuslife.common.UtcClock;
import com.campuslife.voucher.VoucherModels.Claim;
import com.campuslife.voucher.VoucherModels.CreateVoucherRequest;
import com.campuslife.voucher.VoucherModels.MyVoucher;
import com.campuslife.voucher.VoucherModels.NewOffer;
import com.campuslife.voucher.VoucherModels.Page;
import com.campuslife.voucher.VoucherModels.PublicVoucher;
import java.time.Clock;
import java.time.LocalDateTime;
import java.time.temporal.ChronoUnit;
import java.util.List;
import org.springframework.dao.DuplicateKeyException;
import org.springframework.http.HttpStatus;
import org.springframework.stereotype.Service;
import org.springframework.transaction.annotation.Isolation;
import org.springframework.transaction.annotation.Transactional;

@Service
public class VoucherService {
    private final VoucherMapper mapper;
    private final VoucherClaimTransaction claimTransaction;
    private final Clock clock;

    public VoucherService(VoucherMapper mapper, VoucherClaimTransaction claimTransaction, Clock clock) {
        this.mapper = mapper;
        this.claimTransaction = claimTransaction;
        this.clock = clock;
    }

    @Transactional(readOnly = true, isolation = Isolation.REPEATABLE_READ)
    public Page<PublicVoucher> listForShop(long shopId, int page, int size) {
        validateId(shopId);
        long offset = offset(page, size);
        if (mapper.countOnlineShop(shopId) == 0) {
            throw new BusinessException(HttpStatus.NOT_FOUND, "SHOP_NOT_FOUND", "店铺不存在或已下线");
        }
        LocalDateTime now = UtcClock.nowMicros(clock);
        long total = mapper.countPublicVouchers(shopId, now);
        return new Page<>(mapper.findPublicVouchers(shopId, now, offset, size), total, page, size);
    }

    /** 商户为名下店铺发布新优惠券活动（同事务写入活动规则与初始库存）。 */
    @Transactional
    public PublicVoucher createOffer(long shopId, CreateVoucherRequest request, UserPrincipal merchant) {
        if (merchant == null) {
            throw new BusinessException(HttpStatus.UNAUTHORIZED, "AUTH_REQUIRED", "请先登录");
        }
        if (!"MERCHANT".equals(merchant.role())) {
            throw new BusinessException(HttpStatus.FORBIDDEN, "FORBIDDEN", "仅商户可以发布优惠券");
        }
        validateId(shopId);
        Long ownerId = mapper.findShopOwner(shopId);
        if (ownerId == null) {
            throw new BusinessException(HttpStatus.NOT_FOUND, "SHOP_NOT_FOUND", "店铺不存在");
        }
        if (ownerId != merchant.id()) {
            throw new BusinessException(HttpStatus.FORBIDDEN, "FORBIDDEN", "无权为他人店铺发布优惠券");
        }
        if (request == null) {
            throw new BusinessException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "请求体不能为空");
        }
        String title = request.title().strip();
        if (title.isEmpty()) {
            throw new BusinessException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "优惠券标题不能为空");
        }
        if (request.minSpend() < request.discountAmount()) {
            throw new BusinessException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "使用门槛不能低于优惠金额");
        }
        LocalDateTime claimStart = request.claimStart().truncatedTo(ChronoUnit.MICROS);
        LocalDateTime claimEnd = request.claimEnd().truncatedTo(ChronoUnit.MICROS);
        LocalDateTime useEnd = request.useEnd().truncatedTo(ChronoUnit.MICROS);
        if (!claimStart.isBefore(claimEnd) || claimEnd.isAfter(useEnd)) {
            throw new BusinessException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT",
                    "领取开始时间须早于领取截止，且不晚于使用截止时间");
        }

        NewOffer offer = new NewOffer(shopId, title, request.discountAmount(), request.minSpend(),
                claimStart, claimEnd, useEnd);
        mapper.insertOffer(offer);
        mapper.insertStock(offer.getId(), request.initialStock());
        return new PublicVoucher(offer.getId(), shopId, title, request.discountAmount(),
                request.minSpend(), claimStart, claimEnd, useEnd, request.initialStock());
    }

    /** 故意放在事务外：等待独立事务 Bean 完全回滚后，再检查是否因并发重复领取触发唯一键冲突。 */
    public Claim claim(long userId, long voucherId) {
        validateId(voucherId);
        try {
            return claimTransaction.claim(userId, voucherId);
        } catch (DuplicateKeyException exception) {
            if (mapper.countClaim(userId, voucherId) > 0) {
                throw VoucherClaimTransaction.alreadyClaimed();
            }
            throw exception;
        }
    }

    @Transactional(readOnly = true, isolation = Isolation.REPEATABLE_READ)
    public Page<MyVoucher> listMine(long userId, int page, int size) {
        long offset = offset(page, size);
        long total = mapper.countMyVouchers(userId);
        LocalDateTime now = UtcClock.nowMicros(clock);
        List<MyVoucher> items = mapper.findMyVouchers(userId, offset, size).stream()
                .map(item -> item.withEffectiveStatus(now))
                .toList();
        return new Page<>(items, total, page, size);
    }

    private static void validateId(long id) {
        if (id <= 0) {
            throw new BusinessException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "编号必须大于零");
        }
    }

    private static long offset(int page, int size) {
        if (page < 1 || size < 1 || size > 100) {
            throw new BusinessException(HttpStatus.BAD_REQUEST, "INVALID_ARGUMENT", "page必须大于零，size必须介于1和100之间");
        }
        return ((long) page - 1) * size;
    }
}
