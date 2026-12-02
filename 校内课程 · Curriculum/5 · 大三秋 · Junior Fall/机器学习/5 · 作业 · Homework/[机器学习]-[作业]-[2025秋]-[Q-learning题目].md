# Q-learning 房间导航实验

## 环境

![Q-learning 八状态导航图](image/2025秋-Q-learning-q-learning-rooms.svg)

智能体在 A～H 八个状态之间移动，目标是到达 D。合法连接如下：

- A ↔ E；
- B ↔ C，B ↔ F；
- C ↔ G，C → D；
- E ↔ F；
- F ↔ G；
- G ↔ H。

D 是终止状态：程序不从 D 开始，进入 D 后也立即结束。

## 任务

通过 Q-learning 学出每个状态的最佳下一步。

## 算法与参数

Q 表初始化为全 0，按 Q-learning 更新，参数为：

| 参数 | 值 | 含义 |
| --- | --- | --- |
| $\alpha$ | 0.8 | 新估计写入 Q 表的速度 |
| $\gamma$ | 0.95 | 未来奖励的折扣因子 |
| episodes | 1000 | 随机起点训练轮数 |
