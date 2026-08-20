package com.wi.vibe.config;

import org.springframework.beans.factory.annotation.Value;
import org.springframework.context.annotation.Bean;
import org.springframework.context.annotation.Configuration;
import org.springframework.http.client.SimpleClientHttpRequestFactory;
import org.springframework.web.client.RestClient;

@Configuration
public class ChatConfig {

    /**
     * A shared, singleton builder (replaces the auto-configured prototype):
     * tests can MockRestServiceServer.bindTo(...) this same instance and the
     * gateway's lazily-built chat client transparently uses the mock.
     */
    @Bean
    public RestClient.Builder chatRestClientBuilder(@Value("${wi.chat-base-url}") String chatBaseUrl) {
        SimpleClientHttpRequestFactory requestFactory = new SimpleClientHttpRequestFactory();
        requestFactory.setConnectTimeout(3000);
        requestFactory.setReadTimeout(10000);
        return RestClient.builder()
                .baseUrl(chatBaseUrl)
                .requestFactory(requestFactory);
    }
}