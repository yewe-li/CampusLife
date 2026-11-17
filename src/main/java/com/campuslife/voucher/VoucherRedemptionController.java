package com.campuslife.voucher;

import com.campuslife.auth.CurrentUser;
import com.campuslife.auth.UserPrincipal;
import com.campuslife.common.ApiResponse;
import com.campuslife.voucher.VoucherModels.Redemption;
import com.campuslife.voucher.VoucherModels.RedemptionRequest;
import io.swagger.v3.oas.annotations.security.SecurityRequirement;
import org.springframework.web.bind.annotation.PostMapping;
import org.springframework.web.bind.annotation.RequestBody;
import org.springframework.web.bind.annotation.RestController;

@RestController
public class VoucherRedemptionController {
    private final VoucherRedemptionService redemptions;

    public VoucherRedemptionController(VoucherRedemptionService redemptions) {
        this.redemptions = redemptions;
    }

    @PostMapping("/api/merchant/vouchers/redemptions")
    @SecurityRequirement(name = "bearerAuth")
    public ApiResponse<Redemption> redeem(@RequestBody RedemptionRequest request,
                                          @CurrentUser UserPrincipal merchant) {
        return ApiResponse.ok(redemptions.redeem(request, merchant));
    }
}
