package com.example.shortener.model;

import java.util.List;

public record LinkAnalytics(String code, long totalClicks, List<Click> recentClicks) {
}
