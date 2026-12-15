package com.synx.delay;

import org.onlab.rest.AbstractWebApplication;

import java.util.Collections;
import java.util.Set;

/**
 * JAX-RS REST 应用注册类（对应 WEB-INF/web.xml 中的 javax.ws.rs.Application）。
 */
public class DelayWebApplication extends AbstractWebApplication {

    @Override
    public Set<Class<?>> getClasses() {
        return Collections.singleton(DelayWebResource.class);
    }
}
