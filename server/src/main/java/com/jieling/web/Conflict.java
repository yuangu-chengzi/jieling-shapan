package com.jieling.web;

/**
 * 并发写冲突：这一轮读的对话状态，在模型跑完之前已经被别的请求改过了。
 *
 * <p>映射成 409，让前端提示「刷新再试」，而不是把结果硬写进去覆盖别人。
 */
public class Conflict extends RuntimeException {
    public Conflict(String message) {
        super(message);
    }
}
