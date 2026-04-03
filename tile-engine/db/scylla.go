package db

import (
	"log"
	"strings"
	"time"

	"github.com/gocql/gocql"
)

// Session 全局共享的 ScyllaDB 会话池
var Session *gocql.Session

// InitScyllaSession 初始化 ScyllaDB 高并发集群连接
// dbUrl 格式约定例如: "127.0.0.1:9042,192.168.1.100:9042" (逗号分隔的IP)
func InitScyllaSession(hostsStr string, keyspace string) error {
	// 解析传入的 IP 列表
	hosts := strings.Split(hostsStr, ",")

	// 创建集群配置
	cluster := gocql.NewCluster(hosts...)
	cluster.Keyspace = keyspace

	// 生产级高并发调优
	// 1. 设置一致性级别 (LOCAL_ONE 适合单数据中心极速读取)
	cluster.Consistency = gocql.LocalOne

	// 2. 路由策略：TokenAware 机制是 ScyllaDB 极速的秘密
	// 它会让 Go 客户端直接把请求发给持有该 Partition Key 数据的那台物理机，免去二次转发
	cluster.PoolConfig.HostSelectionPolicy = gocql.TokenAwareHostPolicy(gocql.RoundRobinHostPolicy())

	// 3. 每个节点维持的并发连接数 (ScyllaDB 推荐单核 1-2 个连接即可，因为它是异步复用的)
	cluster.NumConns = 4

	// 4. 超时与重试机制 (瓦片请求对延迟极其敏感，超时设短一点，抛错给前端好过死等)
	// TODO：
	cluster.Timeout = 20 * time.Second
	cluster.ConnectTimeout = 50 * time.Second

	// 5. 自动重试策略 (遇到瞬时网络抖动最多重试 2 次)
	cluster.RetryPolicy = &gocql.SimpleRetryPolicy{NumRetries: 2}

	// 建立会话
	session, err := cluster.CreateSession()
	if err != nil {
		return err
	}

	Session = session
	log.Printf("🔌 ScyllaDB 集群连接成功! 节点: %v, Keyspace: %s", hosts, keyspace)
	return nil
}

// CloseSession 释放资源，在优雅停机时调用
func CloseSession() {
	if Session != nil {
		log.Println("🔌 正在关闭 ScyllaDB 连接池...")
		Session.Close()
	}
}
