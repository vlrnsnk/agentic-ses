package com.example.shortener.web;

import com.example.shortener.service.InvalidUrlException;
import com.example.shortener.service.LinkNotFoundException;
import com.example.shortener.web.Dtos.ErrorResponse;
import java.time.Instant;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

@RestControllerAdvice
public class GlobalExceptionHandler {

 @ExceptionHandler({InvalidUrlException.class, HttpMessageNotReadableException.class})
 public ResponseEntity<ErrorResponse> badRequest(Exception e) {
 return build(HttpStatus.BAD_REQUEST, e.getMessage());
 }

 @ExceptionHandler(LinkNotFoundException.class)
 public ResponseEntity<ErrorResponse> notFound(LinkNotFoundException e) {
 return build(HttpStatus.NOT_FOUND, e.getMessage());
 }

 @ExceptionHandler(Exception.class)
 public ResponseEntity<ErrorResponse> other(Exception e) {
 return build(HttpStatus.INTERNAL_SERVER_ERROR, "Internal error");
 }

 private ResponseEntity<ErrorResponse> build(HttpStatus status, String message) {
 return ResponseEntity.status(status).body(new ErrorResponse(
 status.value(), status.getReasonPhrase(), message, Instant.now()));
 }
}
