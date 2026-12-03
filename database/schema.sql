-- ============================================================================
-- KrishiLink (AgriMitra) Production Relational Database Schema
-- Smart India Hackathon (SIH) 2026 — MySQL 8.0+ / MariaDB 10.4+
-- Note: Local development/tests mirror this schema on SQLite via database/db.py
-- ============================================================================

CREATE DATABASE IF NOT EXISTS `agrimitra_db` CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci;
USE `agrimitra_db`;

-- 1. USERS TABLE (All 6 Stakeholders)
CREATE TABLE IF NOT EXISTS `users` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `phone` VARCHAR(15) NOT NULL UNIQUE,
    `password_hash` VARCHAR(255) NOT NULL,
    `role` ENUM('farmer', 'fpo', 'buyer', 'wholesaler', 'distributor', 'delivery_agent') NOT NULL,
    `full_name` VARCHAR(100) NOT NULL,
    `email` VARCHAR(100) NULL,
    `state` VARCHAR(50) NULL,
    `district` VARCHAR(50) NULL,
    `preferred_language` VARCHAR(10) DEFAULT 'en',
    `created_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    `updated_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    INDEX `idx_users_phone` (`phone`),
    INDEX `idx_users_role` (`role`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 2. FARMERS PROFILE TABLE
CREATE TABLE IF NOT EXISTS `farmers` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `user_id` INT NOT NULL UNIQUE,
    `kisan_id` VARCHAR(50) NOT NULL UNIQUE,
    `farm_location` VARCHAR(150) NULL,
    `primary_crops` VARCHAR(255) NULL,
    FOREIGN KEY (`user_id`) REFERENCES `users`(`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 3. FPO PROFILE TABLE
CREATE TABLE IF NOT EXISTS `fpos` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `user_id` INT NOT NULL UNIQUE,
    `fpo_code` VARCHAR(50) NOT NULL UNIQUE,
    `fpo_name` VARCHAR(150) NOT NULL,
    `reg_number` VARCHAR(100) NULL,
    `warehouse_location` VARCHAR(150) NULL,
    FOREIGN KEY (`user_id`) REFERENCES `users`(`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 4. BUYERS PROFILE TABLE
CREATE TABLE IF NOT EXISTS `buyers` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `user_id` INT NOT NULL UNIQUE,
    `buyer_code` VARCHAR(50) NOT NULL UNIQUE,
    `delivery_address` VARCHAR(255) NULL,
    `pincode` VARCHAR(15) NULL,
    FOREIGN KEY (`user_id`) REFERENCES `users`(`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 5. WHOLESALERS PROFILE TABLE
CREATE TABLE IF NOT EXISTS `wholesalers` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `user_id` INT NOT NULL UNIQUE,
    `wholesaler_code` VARCHAR(50) NOT NULL UNIQUE,
    `business_name` VARCHAR(150) NOT NULL,
    `license_no` VARCHAR(100) NULL,
    `city` VARCHAR(100) NULL,
    FOREIGN KEY (`user_id`) REFERENCES `users`(`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 6. DISTRIBUTORS PROFILE TABLE
CREATE TABLE IF NOT EXISTS `distributors` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `user_id` INT NOT NULL UNIQUE,
    `distributor_code` VARCHAR(50) NOT NULL UNIQUE,
    `business_name` VARCHAR(150) NOT NULL,
    `business_type` VARCHAR(100) NULL,
    `city` VARCHAR(100) NULL,
    `storage_capacity` VARCHAR(50) NULL,
    FOREIGN KEY (`user_id`) REFERENCES `users`(`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 7. DELIVERY AGENTS PROFILE TABLE
CREATE TABLE IF NOT EXISTS `delivery_agents` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `user_id` INT NOT NULL UNIQUE,
    `agent_code` VARCHAR(50) NOT NULL UNIQUE,
    `vehicle_type` VARCHAR(50) NULL,
    `vehicle_number` VARCHAR(50) NULL,
    `status` VARCHAR(30) DEFAULT 'available',
    FOREIGN KEY (`user_id`) REFERENCES `users`(`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 8. PRODUCE LISTINGS TABLE
CREATE TABLE IF NOT EXISTS `produce` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `farmer_id` INT NOT NULL,
    `crop_name` VARCHAR(100) NOT NULL,
    `variety` VARCHAR(100) NULL,
    `quantity` DECIMAL(10,2) NOT NULL,
    `unit` VARCHAR(30) DEFAULT 'kg',
    `expected_price` DECIMAL(10,2) NOT NULL,
    `location` VARCHAR(150) NULL,
    `status` ENUM('active', 'sold', 'unlisted') DEFAULT 'active',
    `created_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (`farmer_id`) REFERENCES `farmers`(`id`) ON DELETE CASCADE,
    INDEX `idx_produce_status` (`status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 9. FARMER DELIVERY REQUIREMENTS
CREATE TABLE IF NOT EXISTS `farmer_requirements` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `req_code` VARCHAR(50) NOT NULL UNIQUE,
    `farmer_id` INT NOT NULL,
    `produce_id` INT NULL,
    `crop_name` VARCHAR(100) NOT NULL,
    `quantity` DECIMAL(10,2) NOT NULL,
    `unit` VARCHAR(30) DEFAULT 'kg',
    `pickup_location` VARCHAR(150) NOT NULL,
    `destination_location` VARCHAR(150) NOT NULL,
    `pickup_window` VARCHAR(100) NULL,
    `notes` TEXT NULL,
    `compensation` DECIMAL(10,2) DEFAULT 0.00,
    `trip_distance_km` DECIMAL(6,2) DEFAULT 0.00,
    `delivery_agent_id` INT NULL,
    `status` ENUM('pending', 'accepted', 'in_transit', 'delivered', 'cancelled') DEFAULT 'pending',
    `created_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    `accepted_at` TIMESTAMP NULL,
    `delivered_at` TIMESTAMP NULL,
    FOREIGN KEY (`farmer_id`) REFERENCES `farmers`(`id`) ON DELETE CASCADE,
    FOREIGN KEY (`produce_id`) REFERENCES `produce`(`id`) ON DELETE SET NULL,
    FOREIGN KEY (`delivery_agent_id`) REFERENCES `delivery_agents`(`id`) ON DELETE SET NULL,
    INDEX `idx_req_status` (`status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 10. AUCTIONS TABLE (FPO Live Bidding)
CREATE TABLE IF NOT EXISTS `auctions` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `lot_code` VARCHAR(50) NOT NULL UNIQUE,
    `fpo_id` INT NOT NULL,
    `product_name` VARCHAR(100) NOT NULL,
    `category` VARCHAR(50) DEFAULT 'grains',
    `description` TEXT NULL,
    `quality_grade` VARCHAR(20) DEFAULT 'A',
    `quality_specs` VARCHAR(255) NULL,
    `quantity` DECIMAL(10,2) NOT NULL,
    `unit` VARCHAR(30) DEFAULT 'kg',
    `starting_price` DECIMAL(10,2) NOT NULL,
    `min_increment` DECIMAL(10,2) NOT NULL DEFAULT 0.50,
    `current_highest_bid` DECIMAL(10,2) NOT NULL,
    `current_highest_bidder_id` INT NULL,
    `highest_bidder_user_id` INT NULL,
    `start_time` DATETIME NOT NULL,
    `end_time` DATETIME NOT NULL,
    `status` ENUM('upcoming', 'active', 'ended', 'cancelled') DEFAULT 'active',
    `winner_id` INT NULL,
    `winner_user_id` INT NULL,
    `image_url` VARCHAR(255) NULL,
    `hub_location` VARCHAR(150) NULL,
    `created_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    `updated_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    FOREIGN KEY (`fpo_id`) REFERENCES `fpos`(`id`) ON DELETE CASCADE,
    FOREIGN KEY (`highest_bidder_user_id`) REFERENCES `users`(`id`) ON DELETE SET NULL,
    FOREIGN KEY (`winner_user_id`) REFERENCES `users`(`id`) ON DELETE SET NULL,
    INDEX `idx_auctions_status` (`status`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 11. BIDS TABLE (Immutable bid history)
CREATE TABLE IF NOT EXISTS `bids` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `auction_id` INT NOT NULL,
    `distributor_id` INT NOT NULL,
    `bidder_user_id` INT NULL,
    `bidder_tag` VARCHAR(50) NOT NULL,
    `bid_amount` DECIMAL(10,2) NOT NULL,
    `bid_time` TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (`auction_id`) REFERENCES `auctions`(`id`) ON DELETE CASCADE,
    FOREIGN KEY (`bidder_user_id`) REFERENCES `users`(`id`) ON DELETE SET NULL,
    INDEX `idx_bids_auction` (`auction_id`, `bid_amount` DESC)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 12. TRUSTED STOREFRONT CATALOG
CREATE TABLE IF NOT EXISTS `buyer_catalog` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `sku` VARCHAR(50) NOT NULL UNIQUE,
    `product_name` VARCHAR(150) NOT NULL,
    `category` VARCHAR(50) DEFAULT 'vegetables',
    `price_per_unit` DECIMAL(10,2) NOT NULL,
    `unit` VARCHAR(30) DEFAULT 'kg',
    `stock_qty` DECIMAL(10,2) DEFAULT 1000.00,
    `source_type` ENUM('buyer_catalog', 'mandi_flash') DEFAULT 'buyer_catalog',
    `status` ENUM('active', 'inactive') DEFAULT 'active',
    `created_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 13. ORDERS TABLE
CREATE TABLE IF NOT EXISTS `orders` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `order_code` VARCHAR(50) NOT NULL UNIQUE,
    `user_id` INT NULL,
    `buyer_id` INT NULL,
    `distributor_id` INT NULL,
    `auction_id` INT NULL UNIQUE,
    `fpo_id` INT NULL,
    `farmer_id` INT NULL,
    `product_name` VARCHAR(200) NOT NULL,
    `quantity` DECIMAL(10,2) NOT NULL,
    `unit` VARCHAR(30) DEFAULT 'kg',
    `price_per_unit` DECIMAL(10,2) NOT NULL,
    `total_amount` DECIMAL(12,2) NOT NULL,
    `status` ENUM('pending_payment', 'confirmed', 'processing', 'in_transit', 'delivered', 'cancelled') DEFAULT 'pending_payment',
    `payment_status` ENUM('awaiting_payment', 'payment_confirmed', 'settled', 'failed') DEFAULT 'awaiting_payment',
    `payment_reference` VARCHAR(120) NULL,
    `delivery_address` VARCHAR(255) NULL,
    `items_json` TEXT NULL,
    `idempotency_key` VARCHAR(100) NULL UNIQUE,
    `created_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (`user_id`) REFERENCES `users`(`id`) ON DELETE SET NULL,
    FOREIGN KEY (`buyer_id`) REFERENCES `buyers`(`id`) ON DELETE SET NULL,
    FOREIGN KEY (`auction_id`) REFERENCES `auctions`(`id`) ON DELETE SET NULL,
    FOREIGN KEY (`distributor_id`) REFERENCES `distributors`(`id`) ON DELETE SET NULL,
    FOREIGN KEY (`fpo_id`) REFERENCES `fpos`(`id`) ON DELETE SET NULL,
    FOREIGN KEY (`farmer_id`) REFERENCES `farmers`(`id`) ON DELETE SET NULL,
    INDEX `idx_orders_user` (`user_id`, `created_at` DESC)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 14. DELIVERY TELEMETRY TABLE
CREATE TABLE IF NOT EXISTS `delivery_agent_locations` (
    `agent_id` INT PRIMARY KEY,
    `lat` DECIMAL(9,6) NOT NULL,
    `lng` DECIMAL(9,6) NOT NULL,
    `speed_kmh` DECIMAL(6,2) DEFAULT 0.00,
    `heading` VARCHAR(50) DEFAULT 'Unknown',
    `updated_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP ON UPDATE CURRENT_TIMESTAMP,
    FOREIGN KEY (`agent_id`) REFERENCES `delivery_agents`(`id`) ON DELETE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;

-- 15. NOTIFICATIONS TABLE
CREATE TABLE IF NOT EXISTS `notifications` (
    `id` INT AUTO_INCREMENT PRIMARY KEY,
    `user_id` INT NOT NULL,
    `title` VARCHAR(150) NOT NULL,
    `message` TEXT NOT NULL,
    `type` VARCHAR(50) DEFAULT 'info',
    `is_read` BOOLEAN DEFAULT FALSE,
    `created_at` TIMESTAMP DEFAULT CURRENT_TIMESTAMP,
    FOREIGN KEY (`user_id`) REFERENCES `users`(`id`) ON DELETE CASCADE,
    INDEX `idx_notif_user` (`user_id`, `is_read`)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_unicode_ci;
