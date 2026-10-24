package com.jieling.config;

import org.slf4j.Logger;
import org.slf4j.LoggerFactory;
import org.springframework.context.annotation.Configuration;
import org.springframework.core.io.Resource;
import org.springframework.web.servlet.config.annotation.ResourceHandlerRegistry;
import org.springframework.web.servlet.config.annotation.WebMvcConfigurer;
import org.springframework.web.servlet.resource.PathResourceResolver;

import java.io.IOException;

/**
 * 把前端打包产物（web/dist）当静态目录 serve。
 *
 * <p>前端是纯静态的，换到 Java 后**一行都不用改** —— 这正是定 API 契约的意义。
 *
 * <p>根路径 "/" 不走这里（Spring 的 welcome-page 机制会先接管），
 * 由 {@link RootController} 直接返回 index.html。
 */
@Configuration
public class SpaConfig implements WebMvcConfigurer {

    private static final Logger log = LoggerFactory.getLogger(SpaConfig.class);

    private final DistLocator dist;

    public SpaConfig(DistLocator dist) {
        this.dist = dist;
        if (dist.available()) {
            log.info("前端静态目录：{}", dist.location());
        } else {
            log.warn("找不到前端目录 {} —— 先 cd web && npm run build", dist.path());
        }
    }

    @Override
    public void addResourceHandlers(ResourceHandlerRegistry registry) {
        if (!dist.available()) {
            return;
        }
        registry.addResourceHandler("/**")
                .addResourceLocations(dist.location())
                .resourceChain(true)
                .addResolver(new PathResourceResolver() {
                    @Override
                    protected Resource getResource(String resourcePath, Resource location)
                            throws IOException {
                        if (resourcePath.startsWith("api/")) {
                            return null;                    // 交给控制器
                        }
                        if (!resourcePath.isEmpty()) {
                            Resource requested = location.createRelative(resourcePath);
                            if (requested.exists() && requested.isReadable()) {
                                return requested;
                            }
                        }
                        Resource index = location.createRelative("index.html");
                        return index.exists() && index.isReadable() ? index : null;
                    }
                });
    }
}
