package com.campuslife.voucher;

import com.campuslife.auth.CurrentUser;
import com.campuslife.auth.UserPrincipal;
import com.campuslife.common.ApiResponse;
import com.campuslife.voucher.VoucherModels.Claim;
import com.campuslife.voucher.VoucherModels.CreateVoucherRequest;
import com.campuslife.voucher.VoucherModels.MyVoucher;
import com.campuslife.voucher.VoucherModels.Page;
import com.campuslife.voucher.VoucherModels.PublicVoucher;
import io.swagger.v3.oas.annotations.security.SecurityRequirement;
import jakarta.validation.Valid;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class VoucherController {
    private final VoucherService vouchers;

    public VoucherController(VoucherService vouchers) {
        this.vouchers = vouchers;
    }

    @GetMapping("/api/shops/{shopId}/vouchers")
    public ApiResponse<Page<PublicVoucher>> listForShop(@PathVariable long shopId,
                                                        @RequestParam(defaultValue = "1") int page,
                                                        @RequestParam(defaultValue = "10") int size) {
        return ApiResponse.ok(vouchers.listForShop(shopId, page, size));
    }

    @PostMapping("/api/merchant/shops/{shopId}/vouchers")
    @SecurityRequirement(name = "bearerAuth")
    public ApiResponse<PublicVoucher> createOffer(@PathVariable long shopId,
                                                  @CurrentUser UserPrincipal user,
                                                  @Valid @RequestBody CreateVoucherRequest request) {
        return ApiResponse.ok(vouchers.createOffer(shopId, request, user));
    }

    @PostMapping("/api/vouchers/{id}/claims")
    @SecurityRequirement(name = "bearerAuth")
    public ApiResponse<Claim> claim(@PathVariable long id, @CurrentUser UserPrincipal user) {
        return ApiResponse.ok(vouchers.claim(user.id(), id));
    }

    @GetMapping("/api/me/vouchers")
    @SecurityRequirement(name = "bearerAuth")
    public ApiResponse<Page<MyVoucher>> mine(@CurrentUser UserPrincipal user,
                                             @RequestParam(defaultValue = "1") int page,
                                             @RequestParam(defaultValue = "10") int size) {
        return ApiResponse.ok(vouchers.listMine(user.id(), page, size));
    }
}
