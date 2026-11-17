package com.campuslife.shop;

import com.campuslife.auth.CurrentUser;
import com.campuslife.auth.UserPrincipal;
import com.campuslife.common.ApiResponse;
import io.swagger.v3.oas.annotations.security.SecurityRequirement;
import org.springframework.web.bind.annotation.GetMapping;
import org.springframework.web.bind.annotation.PathVariable;
import org.springframework.web.bind.annotation.RequestMapping;
import org.springframework.web.bind.annotation.RequestParam;
import org.springframework.web.bind.annotation.RestController;

@RestController
@RequestMapping("/api/merchant/shops")
@SecurityRequirement(name = "bearerAuth")
public class MerchantShopController {
    private final ShopService shops;

    public MerchantShopController(ShopService shops) {
        this.shops = shops;
    }

    @GetMapping
    public ApiResponse<ShopPage> list(@CurrentUser UserPrincipal user,
                                      @RequestParam(defaultValue = "1") int page,
                                      @RequestParam(defaultValue = "10") int size) {
        return ApiResponse.ok(shops.listForMerchant(user, page, size));
    }

    @GetMapping("/{id}")
    public ApiResponse<ShopView> detail(@PathVariable long id, @CurrentUser UserPrincipal user) {
        return ApiResponse.ok(shops.detailForMerchant(id, user));
    }
}
