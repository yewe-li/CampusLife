-- 补充店铺列表在省略校区筛选时的联合索引，避免只按类别或价格筛选时退化扫描
ALTER TABLE shops
 ADD INDEX idx_shops_status_category_price(status, category, average_price, id),
 ADD INDEX idx_shops_status_price(status, average_price, id);
