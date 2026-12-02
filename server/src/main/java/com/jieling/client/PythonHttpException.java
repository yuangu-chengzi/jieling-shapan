package com.jieling.client;

import java.io.IOException;

/**
 * Python 返回了非 2xx —— 带上状态码，调用方不用再解析错误字符串。
 *
 * <p>典型场景：任务 hash 过期，Python 回 404；Java 要据此清掉登记，
 * 而不是把「HTTP 404」当普通 IO 错误。
 */
public class PythonHttpException extends IOException {

    private final int statusCode;

    public PythonHttpException(int statusCode, String message) {
        super(message);
        this.statusCode = statusCode;
    }

    public int statusCode() {
        return statusCode;
    }
}
