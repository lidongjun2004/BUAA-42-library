# 电子设计基础训练 Arduino LED 周期闪烁（2024 春）

## 任务

将 13 号引脚设为输出，让 LED 以亮 1 秒、灭 1 秒的周期反复闪烁。

## 提交代码

```cpp
void setup() {
  pinMode(13, OUTPUT);
}

void loop() {
  digitalWrite(13, HIGH);
  delay(1000);
  digitalWrite(13, LOW);
  delay(1000);
}
```

输出周期为 2 秒，频率为 $0.5\ \mathrm{Hz}$，占空比为 $50\%$。
