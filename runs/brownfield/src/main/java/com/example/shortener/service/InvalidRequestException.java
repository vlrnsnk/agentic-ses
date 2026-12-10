package com.example.shortener.service;

public class InvalidRequestException extends RuntimeException {
 public InvalidRequestException(String message) {
 super(message);
 }
}
