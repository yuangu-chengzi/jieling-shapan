package com.jieling.web;

/** 404 用的运行时异常。交给 ApiExceptionHandler 转成契约里的错误形状。 */
public class NotFound extends RuntimeException {
    public NotFound(String message) {
        super(message);
    }
}
