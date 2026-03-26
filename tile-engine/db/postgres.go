package db

import (
	"context"
	"fmt"
	"log"
	"time"

	"github.com/jackc/pgx/v5/pgxpool"
)

// Pool 全局共享的数据库连接池 (首字母大写，暴露给别的包使用)
var Pool *pgxpool.Pool

// InitPGXPool 初始化高并发生产级连接池
func InitPGXPool(dbUrl string) error {
	// 1. 解析传入的连接串
	config, err := pgxpool.ParseConfig(dbUrl)
	if err != nil {
		return fmt.Errorf("解析数据库连接串失败: %v", err)
	}

	// 2. 生产级高并发调优 (极其重要)
	// 设置连接池中最小空闲连接数，防止流量突增时建立连接的耗时拖慢响应
	config.MinConns = 10
	// 设置连接在池中的最长存活时间，防止因为防火墙或网络波动造成僵尸连接
	config.MaxConnLifetime = time.Hour * 1
	// 设置空闲连接的最长存活时间，自动回收长时间不用的连接，节约 PG 内存
	config.MaxConnIdleTime = time.Minute * 30

	// 健康检查间隔，底层会自动 ping 数据库确保连接存活
	config.HealthCheckPeriod = time.Minute * 1

	// 3. 建立连接池
	pool, err := pgxpool.NewWithConfig(context.Background(), config)
	if err != nil {
		return fmt.Errorf("创建数据库连接池失败: %v", err)
	}

	// 4. 测试一下是否真能连通
	if err := pool.Ping(context.Background()); err != nil {
		return fmt.Errorf("无法 ping 通数据库: %v", err)
	}

	// 赋值给全局变量
	Pool = pool
	return nil
}

// ClosePool 释放资源，在优雅停机时调用
func ClosePool() {
	if Pool != nil {
		log.Println("🔌 正在关闭数据库连接池...")
		Pool.Close()
	}
}
