package com.example.shortener.service;

public class LinkNotFoundException extends RuntimeException {
 public LinkNotFoundException(String code) {
 super("Unknown code: " + code);
 }
}
