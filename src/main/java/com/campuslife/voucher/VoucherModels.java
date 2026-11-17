package com.campuslife.voucher;

import jakarta.validation.constraints.Max;
import jakarta.validation.constraints.Min;
import jakarta.validation.constraints.NotBlank;
import jakarta.validation.constraints.NotNull;
import jakarta.validation.constraints.Size;
import java.time.LocalDateTime;
import java.util.List;

public final class VoucherModels {
    private VoucherModels() {
    }

    public record Offer(long id, long shopId, String title, int discountAmount, int minSpend,
                        LocalDateTime claimStart, LocalDateTime claimEnd, LocalDateTime useEnd,
                        int status, int shopStatus) {
    }

    public record PublicVoucher(long id, long shopId, String title, int discountAmount, int minSpend,
                                LocalDateTime claimStart, LocalDateTime claimEnd,
                                LocalDateTime useEnd, int stock) {
    }

    public record CreateVoucherRequest(
            @NotBlank @Size(max = 100) String title,
            @Min(1) @Max(10_000_000) int discountAmount,
            @Min(1) @Max(10_000_000) int minSpend,
            @NotNull LocalDateTime claimStart,
            @NotNull LocalDateTime claimEnd,
            @NotNull LocalDateTime useEnd,
            @Min(1) @Max(1_000_000) int initialStock) {
    }

    /** 供 MyBatis useGeneratedKeys 回填自增主键。 */
    public static final class NewOffer {
        private long id;
        private final long shopId;
        private final String title;
        private final int discountAmount;
        private final int minSpend;
        private final LocalDateTime claimStart;
        private final LocalDateTime claimEnd;
        private final LocalDateTime useEnd;

        public NewOffer(long shopId, String title, int discountAmount, int minSpend,
                        LocalDateTime claimStart, LocalDateTime claimEnd, LocalDateTime useEnd) {
            this.shopId = shopId;
            this.title = title;
            this.discountAmount = discountAmount;
            this.minSpend = minSpend;
            this.claimStart = claimStart;
            this.claimEnd = claimEnd;
            this.useEnd = useEnd;
        }

        public long getId() { return id; }
        public void setId(long id) { this.id = id; }
        public long getShopId() { return shopId; }
        public String getTitle() { return title; }
        public int getDiscountAmount() { return discountAmount; }
        public int getMinSpend() { return minSpend; }
        public LocalDateTime getClaimStart() { return claimStart; }
        public LocalDateTime getClaimEnd() { return claimEnd; }
        public LocalDateTime getUseEnd() { return useEnd; }
    }

    public record Claim(String id, long voucherId, String redeemCode, LocalDateTime expiresAt,
                        String status, LocalDateTime createdAt) {
        @Override
        public String toString() {
            return "Claim[id=" + id + ", voucherId=" + voucherId + ", redeemCode=REDACTED, status=" + status + "]";
        }
    }

    public record MyVoucher(String id, long voucherId, String redeemCode, LocalDateTime expiresAt,
                            String status, LocalDateTime createdAt, String voucherTitle,
                            String shopName, LocalDateTime redeemedAt) {
        public MyVoucher withEffectiveStatus(LocalDateTime now) {
            if ("ISSUED".equals(status) && !now.isBefore(expiresAt)) {
                return new MyVoucher(id, voucherId, redeemCode, expiresAt, "EXPIRED",
                        createdAt, voucherTitle, shopName, redeemedAt);
            }
            return this;
        }

        @Override
        public String toString() {
            return "MyVoucher[id=" + id + ", voucherId=" + voucherId + ", redeemCode=REDACTED, status=" + status + "]";
        }
    }

    public record RedemptionRequest(String redeemCode) {
        @Override
        public String toString() {
            return "RedemptionRequest[redeemCode=REDACTED]";
        }
    }

    public record Redemption(String id, long voucherId, long shopId, String voucherTitle,
                             String shopName, String status, LocalDateTime redeemedAt) {
    }

    public record RedemptionRow(String id, long voucherId, LocalDateTime expiresAt, String status) {
    }

    public record RedemptionShop(long shopId, long merchantId, String voucherTitle, String shopName) {
    }

    public record Page<T>(List<T> items, long total, int page, int size) {
    }
}
