from cassandra.cluster import Cluster

# 连接
cluster = Cluster(['127.0.0.1'])
session = cluster.connect('ard_satellite')

# 查询
rows = session.execute("select webp_data from vis_scene_pyramid where scene_id='SCspyo54r33'")

# 导出成 webp 图片
with open("output.webp", "wb") as f:
    f.write(rows.one().webp_data)