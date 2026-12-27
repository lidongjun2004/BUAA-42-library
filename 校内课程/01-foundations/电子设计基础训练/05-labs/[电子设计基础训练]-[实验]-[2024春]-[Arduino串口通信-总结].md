# 电子设计基础训练 Arduino 串口接收与回显（2024 春）

## 任务

1. 以 9600 波特率接收一个字节并回显；
2. 读取当前缓冲区的多个字节，拼成字符串后回显。

## 提交代码

单字节版的核心代码：

```cpp
if (Serial.available() > 0) {
  x = Serial.read();
  Serial.print("I have received:");
  Serial.println(x);
}
```

多字节版通过循环追加：

```cpp
String comData = "";
while (Serial.available() > 0) {
  x = Serial.read();
  comData = comData + x;
}
Serial.println(comData);
```

这份提交能把“当前已到达”的字节拼起来，但没有明确的消息结束符。数据分批到达时，一条完整消息可能被拆成多次输出。
