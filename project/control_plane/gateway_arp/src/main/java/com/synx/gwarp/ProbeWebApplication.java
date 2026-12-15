package com.synx.gwarp;

import org.onlab.rest.AbstractWebApplication;

import java.util.Set;

/**
 * ONOS 北向 REST 应用注册入口（挂载于 {@code /onos/gwarp/*}）。
 */
public class ProbeWebApplication extends AbstractWebApplication {
    @Override
    public Set<Class<?>> getClasses() {
        return getClasses(ProbeWebResource.class);
    }
}
