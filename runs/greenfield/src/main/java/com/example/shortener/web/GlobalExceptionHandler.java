package com.example.shortener.web;

import com.example.shortener.service.InvalidRequestException;
import com.example.shortener.service.NotFoundException;
import com.example.shortener.web.Dtos.ErrorResponse;
import org.springframework.http.HttpStatus;
import org.springframework.http.ResponseEntity;
import org.springframework.http.converter.HttpMessageNotReadableException;
import org.springframework.web.bind.annotation.ExceptionHandler;
import org.springframework.web.bind.annotation.RestControllerAdvice;

@RestControllerAdvice
public class GlobalExceptionHandler {

 @ExceptionHandler({InvalidRequestException.class, HttpMessageNotReadableException.class})
 public ResponseEntity<ErrorResponse> badRequest(Exception e) {
 String msg = e instanceof InvalidRequestException ? e.getMessage() : "Malformed request body";
 return build(HttpStatus.BAD_REQUEST, msg);
 }

 @ExceptionHandler(NotFoundException.class)
 public ResponseEntity<ErrorResponse> notFound(NotFoundException e) {
 return build(HttpStatus.NOT_FOUND, e.getMessage());
 }

 private ResponseEntity<ErrorResponse> build(HttpStatus status, String message) {
 return ResponseEntity.status(status)
 .body(new ErrorResponse(status.value(), status.getReasonPhrase(), message));
 }
}
