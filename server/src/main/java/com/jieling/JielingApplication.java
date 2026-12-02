package com.jieling;

import org.springframework.boot.SpringApplication;
import org.springframework.boot.autoconfigure.SpringBootApplication;

/**
 * 解铃沙盘 · Java 控制面。
 *
 * <p>职责边界（见 docs/API契约.md 与 docs/进度交接.md）：
 * <ul>
 *   <li>Java 是**唯一写者** —— 案子、方案版本、推演记录都只在这里落库；</li>
 *   <li>Python 无状态 —— 只做分析和推演，一次调用一个纯函数，不碰业务表。</li>
 * </ul>
 */
@SpringBootApplication
public class JielingApplication {
    public static void main(String[] args) {
        SpringApplication.run(JielingApplication.class, args);
    }
}
